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
        self.conversation = getattr(job, "conversation", None)
        self.computer_status = getattr(job, "computer_status", None)
        self.specialist = getattr(job, "specialist", None)
        self.grants = {}
        self.issue_grant = None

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
        # Only this exact, path-free operation can skip the user prompt. It still
        # needs a per-call transport grant and the normal before/after scope checks.
        overview = name == "computer_status" and args == {"op": "overview", "args": {}}
        if overview:
            info["description"] = ("自动读取并发送给模型的系统概况包括 Windows 版本号、逻辑处理器数、"
                                   "进程位数、内存占用和项目盘容量及余量。")
        if name == "specialist":
            from .specialist import describe
            if not self.specialist or set(args) != {"op","args"}:
                return False
            info["description"] = describe(args["op"],args["args"])
        self.calls[question.callId] = (info, False)
        self.job.emit("ToolCallRequested", **info)
        self.job.audit("arguments", tool_call_id=info["tool_call_id"], arguments=args)
        if not permitted(name, args, self.root, self.scope):
            return False
        handlers = {"live2d":self.live, "interaction":self.interaction, "conversation":self.conversation,
                    "computer_status":self.computer_status,"specialist":self.specialist}
        if name in handlers and (not handlers[name] or set(args)!={"op","args"}
                                 or not isinstance(args["op"],str) or not isinstance(args["args"],dict)):
            return False
        if name == "computer_status" and not overview:
            return False
        if name == "conversation":
            descriptions = {
                "summarize": "生成会话总结 · 将发送本会话的问答摘录给 DeepSeek，可能计费。",
                "summaries": "将当前会话最近 20 条总结的脱敏摘录发给模型。",
                "history": "将当前会话指定轮次的脱敏问答摘录发给模型。",
                "jump": "在当前会话窗口跳转到指定轮次。",
            }
            if args["op"] not in descriptions:
                return False
            info["description"] = descriptions[args["op"]] + f"\nconversation · {clean(raw)}"
        if not overview and not self.job.ask(info, raw, self.scope):
            return False
        self.check()
        if not permitted(name, args, self.root, self.scope):
            return False
        if name in handlers:
            issue = self.issue_grant
            if issue is None or not issue(question.callId, (handlers[name], args["op"], args["args"])):
                return False
        if name == "conversation" and args["op"] in ("jump","summarize"):
            command = {"op": args["op"]}
            if args["op"] == "jump":
                command["round"] = args["args"].get("round")
            info = dict(info, conversation=command)
        self.calls[question.callId] = (info, True)
        return True

    def result(self, data):
        message = data["message"]
        entry = self.calls.get(message["toolCallId"])
        if entry:
            info, allowed = entry
            ok = allowed and not message.get("isError")
            # Do not retain a second copy of recalled excerpts or transcripts in the activity log.
            output = dict(ok=ok) if info["name"] == "specialist" else message.get("content")
            self.job.audit("output", tool_call_id=info["tool_call_id"], output=output)
            self.job.emit("ToolResult", **info, allowed=allowed, ok=ok)
