"""外部命令行的公开 JSON 行协议。只转发白名单字段。"""
import json
from pathlib import Path
import subprocess
import threading
import time


def supported(prefix: list, key: str) -> bool:
    """官方入口支持 JSON，用户自定义包装器保留纯文本协议。"""
    binary = Path(prefix[0]).stem.lower()
    return key in ("codex", "dsh") and (binary == key or binary == "node" and len(prefix) == 2)


class Projection:
    """把不同执行器的公开事件投影为同一份节点轨迹。"""

    def __init__(self, log) -> None:
        self.log = log
        self.answer = ""
        self.calls = {}

    def consume(self, event: dict) -> None:
        """忽略未声明的事件，终态回答单独交回工作流。"""
        kind = event.get("type")
        if kind == "final":
            self.answer = event.get("text", "")
        elif kind == "status" and event.get("phase") in ("step_start", "step_end"):
            self.log("model" if event["phase"] == "step_start" else "modelEnd",
                     step=event.get("step"), usage=event.get("usage", {}))
        elif kind == "tool_call":
            self.request(event["callId"], event["tool"], event.get("input"))
        elif kind == "tool_result":
            self.result(event["callId"], event["status"] == "completed", event.get("result"))
        elif kind in ("item.started", "item.completed"):
            self._codex(event["item"], kind == "item.completed")
        elif kind == "turn.completed":
            self.log("modelEnd", usage=event.get("usage", {}))
        elif kind == "turn.started":
            self.log("model")

    def request(self, key, name, arguments):
        """外部执行器自行管理授权，不伪造本机审批。"""
        self.calls[key] = name
        self.log("ToolCallRequested", name=name, tool_call_id=key, arguments=arguments, external=True)

    def result(self, key, ok, output):
        """保留来源及失败结果。"""
        self.log("ToolResult", name=self.calls.get(key, "外部工具"), tool_call_id=key, ok=ok, output=output)

    def _codex(self, item, done):
        kind = item.get("type")
        if kind == "agent_message" and done:
            self.answer = item["text"]
        if kind not in ("mcp_tool_call", "command_execution", "file_change", "web_search"):
            return
        key = item["id"]
        if key not in self.calls:
            self.request(key, item.get("tool", kind), item.get("arguments", item.get("command", item.get("query"))))
        if done:
            self.result(key, item.get("status") != "failed" and not item.get("exit_code"),
                        item.get("aggregated_output", item.get("result", item.get("error", item.get("changes")))))
            for change in item.get("changes", []):
                if change.get("path") and item.get("status") != "failed":
                    self.log("file", change=dict(path=change["path"]), tool_call_id=key)


def collect(child: subprocess.Popen, prompt: str, guard, deadline: float, log) -> bytes:
    """读线程消费工具流，控制线程仍可取消和检查权限。"""
    view = Projection(log)
    errors = []

    def read() -> None:
        try:
            for line in child.stdout:
                view.consume(json.loads(line))
        except Exception as exc:
            errors.append(type(exc).__name__)

    reader = threading.Thread(target=read, daemon=True)
    reader.start()
    child.stdin.write(prompt.encode("utf8"))
    child.stdin.close()
    while reader.is_alive() or child.poll() is None:
        guard()
        if errors:
            raise ValueError("外部 Agent 事件格式无效")
        if time.monotonic() >= deadline:
            raise TimeoutError("外部 Agent 超时。")
        if reader.is_alive():
            reader.join(.2)
        else:
            time.sleep(.05)
    guard()
    if errors or not isinstance(view.answer, str):
        raise ValueError("外部 Agent 未返回有效事件")
    return view.answer.encode("utf8")
