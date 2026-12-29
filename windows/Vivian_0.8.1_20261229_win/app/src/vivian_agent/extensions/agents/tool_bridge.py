"""将引擎工具请求转给工作台。拒绝未知授权、非本项目路径和迟到的答复。"""
import json
from uuid import uuid4

from deepseek_harness import ApprovalRequestParams
from deepseek_harness.errors import TransportClosedError
from vivian_agent.workbench.journal import clean


def permitted(name, args, root, scope):
    if name in {"pwsh", "powershell", "bash"}:
        return scope[3] == "danger"
    if name in {"read", "write", "edit", "read_image", "glob", "grep"}:
        path = args.get("file_path", args.get("path", "."))
        if not isinstance(path, str) or path.startswith(("//", "\\\\")):
            return False
        target = (root / path).resolve()
        if not target.is_relative_to(root):
            return False
        parts = target.relative_to(root).parts
        if any(p.lower().startswith((".fusion-", ".git", ".env")) or ":" in p for p in parts):
            return False
        if name in {"write", "edit"} and target.exists() and target.stat().st_nlink != 1:
            return False
    return True


class ToolBridge:
    def __init__(self, job, root, check, scope):
        self.job, self.root, self.check, self.scope = job, root, check, scope
        self.calls = {}
        self.live = getattr(job,"live2d",None)
        self.interaction = getattr(job, "interaction", None)
        self.grants = {}

    def serve(self, client):
        while True:
            try:
                request = client.next_request()
            except (TransportClosedError, OSError):
                return
            try:
                allowed = request.method == "approval/request" and self.ask(request.payload)
            except Exception:
                allowed = False
            try:
                client.respond(request.id, {"outcome": "allowed-once" if allowed else "rejected"})
            except (TransportClosedError, OSError, RuntimeError):
                return

    def ask(self, payload):
        question = ApprovalRequestParams.model_validate(payload)
        if question.sessionId != self.job.state["turn_id"] or not question.callId:
            return False
        item = json.loads(question.reason or "{}")
        name, args = question.toolName, item["args"]
        if item["tool"] != name or not isinstance(args, dict) or question.callId in self.calls:
            return False
        self.check()
        raw = json.dumps(args, ensure_ascii=False, sort_keys=True)
        info = dict(name=name, tool_call_id=uuid4().hex,
                    description=f"{name} · {self.root}\n{clean(raw)}")
        self.calls[question.callId] = (info, False)
        self.job.emit("ToolCallRequested", **info)
        self.job.audit("arguments", tool_call_id=info["tool_call_id"], arguments=args)
        if not permitted(name, args, self.root, self.scope):
            return False
        if name=="live2d" and (not self.live or set(args)!={"op","args"}
                              or not isinstance(args["op"],str) or not isinstance(args["args"],dict)):
            return False
        if name=="interaction" and (not self.interaction or set(args)!={"op","args"}
                                   or not isinstance(args["op"],str) or not isinstance(args["args"],dict)):
            return False
        if not self.job.ask(info, raw, self.scope):
            return False
        self.check()
        if not permitted(name, args, self.root, self.scope):
            return False
        if name in ("interaction","live2d"):
            fn = self.interaction if name=="interaction" else self.live
            self.grants[question.callId]=(fn,args["op"],args["args"])
        self.calls[question.callId] = (info, True)
        return True

    def result(self, data):
        message = data["message"]
        entry = self.calls.get(message["toolCallId"])
        if entry:
            info, allowed = entry
            self.job.audit("output", tool_call_id=info["tool_call_id"], output=message.get("content"))
            self.job.emit("ToolResult", **info, allowed=allowed, ok=allowed and not message.get("isError"))
