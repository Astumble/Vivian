"""无界面的会话执行器，使用本项目的 SDK 源码和锁定的 Node 运行时。"""
import os
from pathlib import Path
import threading
from time import perf_counter
from pydantic import BaseModel
from vivian_agent.application.runtime import AgentFailure
from .review import credential, endpoint

ROOT = Path(__file__).resolve().parents[5]
on_measurement = None  # Optional, local statistics only. Never hand over a message or request.


def _measure(group, phase, **values):
    if on_measurement is not None:
        try:
            on_measurement(group, phase, **values)
        except Exception:
            pass  # A disconnected observer cannot fail a turn.


class WaitResponse(BaseModel):
    """SDK session/wait 成功返回空对象。"""


def runtime(workspace, home, shell, stage=None):
    from deepseek_harness import HarnessClient, HarnessConfig
    key, issue = credential()
    if issue:
        raise AgentFailure(issue)
    home.mkdir(parents=True, exist_ok=True)
    env = dict(DSH_TELEMETRY_DISABLED="1", DSH_TOOLS_MODE="native", DSH_PERMISSION_MODE="workspace-write",
               VIVIAN_SHELL="1" if shell else "0", DEEPSEEK_API_KEY=key,
               DEEPSEEK_BASE_URL=endpoint())
    env.update(stage or {})
    return HarnessClient(HarnessConfig(vivian_root=ROOT, cwd=str(workspace), dsh_home=str(home),
                         patches=(str(ROOT / "harness/vivian/vivian.patch.yml"),), env=env,
                         initialize_timeout_seconds=45, request_timeout_seconds=360))


def execute(job, root, home, prompt, check, scope):
    from deepseek_harness.api import final_response, finish_reason
    from .tool_bridge import ToolBridge
    tools = ToolBridge(job, root, check, scope)
    key = job.state["turn_id"]
    group = key[:12]
    events = []
    step_at = None

    def measure_event(event):
        nonlocal step_at
        # SessionEvent.time is the source's Unix time in ms. The SDK may drain several
        # notifications together, so the interval between callbacks is not step duration.
        if on_measurement is not None:
            kind = event["type"]
            data = event.get("data") or {}
            if kind == "step/start":
                step_at = (data.get("step"),event.get("time"))
                _measure(group,"step", steps=data.get("step"))
            elif kind in {"assistant/message", "assistant/attempt"}:
                values = {}
                end = event.get("time")
                if (step_at and data.get("step")==step_at[0] and type(end) is int
                        and type(step_at[1]) is int and end>=step_at[1]):
                    values["ms"] = end-step_at[1]
                usage = data.get("usage") or {}
                for source, target in (("inputTokens","inTokens"), ("outputTokens","outTokens"),
                                       ("cacheReadTokens","cached")):
                    if isinstance(usage, dict) and type(usage.get(source)) is int and usage[source] >= 0:
                        values[target] = usage[source]
                if kind == "assistant/message":
                    values["output"] = len(final_response([event]))
                _measure(group,"attempt" if kind == "assistant/attempt" else "partial" if data.get("interrupted")
                         else "reply", **values)

    def select(notification):
        # Tap the current root session on arrival. The regular wait loop still owns
        # result handling, approvals and completion. Never block the reader on the UI.
        if notification.payload.get("sessionId") != key:
            return False
        if notification.method == "session.event":
            try:
                measure_event(notification.payload["event"])
            except Exception:
                pass
        return True

    def observe(notification):
        if notification.method == "session.event" and notification.payload.get("sessionId") == key:
            event = notification.payload["event"]
            if event["type"] == "tool/result":
                tools.result(event["data"])
            elif event["type"] in {"turn/end", "assistant/message"}:
                events.append(event)

    from .stage_tool import transport
    boot = perf_counter()
    _measure(group,"boot")
    with (transport(tools) as stage, runtime(root, home, scope[3] == "danger", stage) as client,
          job.interruptible(client.close)):
        # __enter__ has spawned the fresh process. Use its module loading time for
        # local context preparation, on the owning thread, before sending any prompt.
        if callable(prompt):
            prompt = prompt()
            check()
        client.initialize(cwd=str(root), provider="deepseek-official",
                          model=os.getenv("VIVIAN_MODEL", "deepseek-flash"), approval_requests=True)
        _measure(group,"ready", ms=1000 * (perf_counter() - boot))
        threading.Thread(target=tools.serve, args=(client,), daemon=True).start()
        check()
        with client.subscribe_notifications(select) as feed:
            _measure(group,"submit", input=len(prompt))
            client.session_prompt(key, [{"type": "text", "text": prompt}])
            client.request("session/wait", {"sessionId": key}, response_model=WaitResponse,
                           notification_subscription=feed, on_notification=observe)
    if finish_reason(events) != "completed":
        # Harness includes the provider's raw body in error.message. It must stay private.
        end = next((event for event in reversed(events) if event["type"] == "turn/end"), {})
        failure = end.get("data", {}).get("reason", {}).get("error")
        if isinstance(failure, dict):
            status = failure.get("status")
            category = {400: "DEEPSEEK_REQUEST", 401: "DEEPSEEK_AUTH", 402: "DEEPSEEK_BALANCE",
                        403: "DEEPSEEK_FORBIDDEN", 422: "DEEPSEEK_REQUEST", 429: "DEEPSEEK_LIMIT",
                        500: "DEEPSEEK_SERVICE", 502: "DEEPSEEK_SERVICE", 503: "DEEPSEEK_SERVICE",
                        504: "DEEPSEEK_SERVICE"}.get(status) if isinstance(status, int) else None
            if category:
                raise AgentFailure(category)
            if failure.get("code") in ("NETWORK", "TIMEOUT", "CONNECTION"):
                raise AgentFailure("DEEPSEEK_CONNECTION")
        raise RuntimeError("会话未完成")
    return final_response(events)
