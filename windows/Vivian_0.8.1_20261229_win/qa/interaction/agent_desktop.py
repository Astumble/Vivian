"""Real Harness and workflow tool requests with a loopback model and owned Win32 fixtures."""

from pathlib import Path
import json
import sys
import time
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [
    str(ROOT / p)
    for p in (".", "app", "app/src", "tests", "harness/python/sdk/src", "harness/python/sdk/tests")
]
import win32gui
from pytest import MonkeyPatch
from native_app.clients import install
from native_app.commercial import _desktop_handler
from native_app.interaction.windows import label
from native_app.live2d.profile import save
from test_commands_runtime import _Completion, _ModelServer
from test_workbench import configure, run_turn
from vivian_agent.service import LocalService
from vivian_agent.bootstrap.workspace import close_workbench

out = ROOT / "reports/interaction" / time.strftime("desktop-agent-%Y%m%d-%H%M%S")
out.mkdir(parents=True)
print(out, flush=True)
history = []


def record(**data):
    history.append(data)
    save(out / "report.json", history)
    print(data, flush=True)


def call(op, **args):
    result = host.interaction.request(dict(version=1, op=op, args=args))
    assert result["ok"], result
    return result


def invoke(op, **args):
    return _Completion("", tool_call=("interaction", {"op": op, "args": args}))


def exercise():
    call("runtime.start")
    desk = host.interaction.live.desk
    a, b = call("desktop.samples")["windows"]
    steps = [
        dict(window=a, action="switch"),
        dict(window=a, action="type", target="11", text="第一段"),
        dict(window=a, action="click", target="12"),
        dict(window=b, action="switch"),
        dict(window=b, action="type", target="11", text="第二段"),
    ]
    call("desktop.authorize", windows=[a, b], level=2, batch=True, agent=True, confirm=True)
    replies.extend(
        [invoke("desktop.observe", window=a), invoke("desktop.plan", steps=steps), _Completion("完成练习")]
    )
    state, events = run_turn(wb, "按指定顺序填写两个练习框", "allow")
    results = [e["data"]["ok"] for e in events if e["type"] == "ToolResult"]
    assert state["status"] == "completed" and results == [True, True], results
    assert sum(e["type"] == "ApprovalRequested" for e in events) == 2
    inputs = [label(win32gui.GetDlgItem(desk.local_handle(k), 11)) for k in [a, b]]
    assert inputs == ["第一段", "第二段"] and not desk.grants
    prompts = json.dumps(model.captured()[-1]["messages"], ensure_ascii=False)
    assert (
        "targets" in prompts
        and "done" in prompts
        and "独立练习窗口" not in prompts
        and "image/png" not in prompts
    )
    record(entry="dialog", host_approvals=2, steps=len(steps), confirmed=inputs, revoked=True)
    call("desktop.authorize", windows=[b], level=2, batch=True, agent=True, confirm=True)
    replies.extend(
        [
            invoke(
                "desktop.plan",
                steps=[dict(window=b, action="switch"), dict(window=b, action="click", target="13")],
            ),
            _Completion("已拒绝，终止练习"),
        ]
    )
    note = wb.create_note({"title": "练习工作流"})["note"]["meta"]["id"]
    plan = dict(
        entry=note, limit=4, steps={note: dict(agent="vivian", review=True, next="", match="", contains="")}
    )
    command = wb.turns.orchestration.command
    run = command(dict(action="start", plan=plan, confirm=True, request=uuid4().hex))["run"]
    end = time.monotonic() + 80
    approvals = []
    while run["active"] and time.monotonic() < end:
        if run["pending"]:
            approvals.append(run["pending"]["kind"])
            command(dict(action="decide", id=run["id"], token=run["pending"]["token"], allow=True))
        pending = desk.status()["pending"]
        if pending:
            assert pending["risk"] == 3
            approvals.append("L3-denied")
            assert call("desktop.confirm", token=pending["token"], allow=False)["status"] == "denied"
        time.sleep(0.08)
        run = command(dict(action="status"))["run"]
    assert approvals == ["step", "tool", "L3-denied"] and not run["active"] and not desk.grants, approvals
    assert "denied" in json.dumps(model.captured()[-1]["messages"])
    record(entry="workflow", decisions=approvals, revoked=True)
    call("desktop.authorize", windows=[a], level=2, batch=False, confirm=True)
    token = call("desktop.plan", steps=steps[:2])["token"]
    call("dialog.correct", text="更正为修订后的文字")
    corrected = desk.status()["correction"]["steps"][1]["text"]
    assert corrected == "修订后的文字" and not desk.grants
    assert not host.interaction.request(
        dict(version=1, op="desktop.confirm", args=dict(token=token, allow=True))
    )["ok"]
    record(entry="local", draft=corrected, stale_denied=True)
    assert not any(line["message"] == "桌面任务已完成。" for line in host.interaction.logs)
    call("settings.set", busy=True, cooldown=0)
    call("desktop.authorize", windows=[a], level=2, batch=True, confirm=True)
    assert (
        call(
            "desktop.plan",
            steps=[dict(window=a, action="switch"), dict(window=a, action="click", target="12")],
        )["status"]
        == "done"
    )
    for expected, busy in [("delay", True), ("proactive", False)]:
        call("settings.set", busy=busy)
        until = time.monotonic() + 3
        while time.monotonic() < until:
            state = call("state.get")
            if state["decision"].get("action") == expected:
                break
            time.sleep(0.04)
        assert state["decision"]["source"] == "desktop" and state["decision"]["action"] == expected
        assert not state["output"]["playing"] and not state["output"]["speaker"]
    assert state["caption"] == "桌面任务已完成。"
    record(
        entry="console", busy_deferred=True, caption=state["caption"], duplicate=False, speaker=False, ok=True
    )


replies = []
with _ModelServer(replies) as model, MonkeyPatch.context() as env:
    configure(env, out, model)
    service = LocalService(out / "workspace", host_url="http://127.0.0.1:1")
    service.dispatcher = None
    wb = service.workbench
    install(wb)
    host = _desktop_handler(service, "desktop-qa")
    try:
        exercise()
    finally:
        host.interaction.close()
        host.companion.close()
        close_workbench(wb)
