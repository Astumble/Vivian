"""工具注册和审批检查，工具只接收已验证的参数与受限执行函数。"""
import json
import uuid
from dataclasses import dataclass
from jsonschema import Draft202012Validator


@dataclass(frozen=True)
class ToolSpec:
    """声明工具的输入和副作用。"""
    name: str
    description: str
    input_schema: dict
    side_effect: bool
    requires_approval: bool


class ToolRegistry:
    """不动态加载用户工作区中的 Python 代码。"""

    def __init__(self):
        """每个工作区拥有显式工具集合。"""
        self.entries = {}

    def register(self, spec: ToolSpec, run) -> None:
        """不允许同名覆盖。"""
        Draft202012Validator.check_schema(spec.input_schema)
        if spec.name in self.entries:
            raise ValueError("duplicate tool")
        self.entries[spec.name] = (spec, run)

    def call(self, job, name: str, args: dict):
        """冻结请求参数，执行前再检查工作范围。"""
        spec, run = self.entries[name]
        raw = json.dumps(args, sort_keys=True)
        Draft202012Validator(spec.input_schema).validate(json.loads(raw))
        scope = job.check()
        key = uuid.uuid4().hex
        info = dict(tool_call_id=key, name=name, description=spec.description)
        job.emit("ToolCallRequested", **info)
        job.audit("arguments", tool_call_id=key, arguments=args)
        if spec.requires_approval or spec.side_effect:
            if not job.ask(info, raw, scope):
                job.emit("ToolResult", **info, allowed=False)
                return None
        else:
            job.audit("Approval", decision="auto", **info)
        job.boundary()
        if job.check() != scope:
            raise PermissionError("scope changed")
        with job.lock:
            job.boundary()
            try:
                result = run(**json.loads(raw))
            except Exception:
                job.emit("ToolResult", **info, allowed=True, ok=False)
                raise
            job.audit("output", tool_call_id=key, output=result)
            job.emit("ToolResult", **info, allowed=True, ok=True)
        return result
