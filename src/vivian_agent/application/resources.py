"""工作台命令的应用边界。传入已绑定的操作，禁止从网络请求反射任意方法。"""
from collections.abc import Callable, Mapping
from typing import Any

from vivian_agent.shared.errors import NoteNotFound, WorkbenchError

Payload = dict[str, Any]
Action = Callable[[str, Payload], Payload]


class ResourceFailure(Exception):
    """业务拒绝保留交互标记，意外异常不经过此通道。"""

    def __init__(self, code: str, message: str, details: Payload | None = None):
        super().__init__(code)
        self.code = code
        self.message = message
        self.details = details or {}


FLAGS = {
    "conflict": "NOTE_CONFLICT", "request_conflict": "REQUEST_CONFLICT", "pending": "REQUEST_CONFLICT",
    "needs_cycle_confirm": "FLOW_CYCLE", "duplicate": "EDGE_DUPLICATE", "denied": "PERMISSION_DENIED",
    "needs_confirm": "APPROVAL_REQUIRED", "refused": "FLOW_REFUSED",
}


class ResourceService:
    """调用与旧版共享的业务操作，返回不带传输层封套的数据。"""

    def __init__(self, actions: Mapping[str, Action]):
        self.actions = dict(actions)

    def execute(self, operation: str, key: str = "", data: Payload | None = None) -> Payload:
        action = self.actions.get(operation)
        if action is None:
            raise ResourceFailure("NOT_FOUND", "未注册的工作台操作")
        try:
            result = action(key, data or {})
        except NoteNotFound as error:
            raise ResourceFailure("NOTE_NOT_FOUND", "笔记不存在") from error
        except WorkbenchError as error:
            raise ResourceFailure("INVALID_ARGUMENT", str(error)) from error
        except OSError as error:
            raise ResourceFailure("STORAGE_ERROR", "工作区读写失败") from error
        if result.get("ok") is True:
            return {k: v for k, v in result.items() if k != "ok"}
        code = next((value for flag, value in FLAGS.items() if result.get(flag)), "INVALID_ARGUMENT")
        fields = {*FLAGS, "cycle", "permission", "preview", "hint", "stopped", "note", "turn", "run"}
        details = {k: v for k, v in result.items() if k in fields}
        if operation == "runNote" and "run" in result:
            code = "AGENT_UNAVAILABLE"
        raise ResourceFailure(code, result.get("error") or "请先确认操作", details)
