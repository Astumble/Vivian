"""旧 API 和执行记录的异常边界。仅输出操作和类型，不拼接原始异常内容。"""
from typing import Literal

Operation = Literal["service", "note", "flow", "model", "swap", "turn", "static", "request", "assign", "discovery"]
_LABELS = {
    "discovery": "获取候选项目失败",
    "service": "本地服务调用失败", "flow": "链路执行失败", "note": "智能体回合失败",
    "model": "切换模型失败", "swap": "构建失败（旧代继续服务）", "turn": "回合失败",
    "static": "读取界面资源失败", "request": "请求处理失败", "assign": "笔记已创建但挂方框失败",
}


def failure_message(operation: Operation, error: Exception) -> str:
    """外部异常可能携带 Authorization、完整请求 URL 或文件正文。"""
    return f"{_LABELS[operation]}（{type(error).__name__}）"


def failure_payload(operation: Operation, error: Exception) -> dict[str, object]:
    """沿用工作台约定的字段。v1 接口另有公开的错误码契约。"""
    return {"ok": False, "error": failure_message(operation, error)}
