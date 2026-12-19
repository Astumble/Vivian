"""运行时协议。应用层只消费事件，适配器决定执行方式。"""
from collections.abc import Iterator
from typing import Protocol, Literal

type AgentEvent = dict
type ApprovalDecision = Literal["allow", "deny"]


class AgentRuntime(Protocol):
    """每个实现必须允许后台消费和独立控制。"""

    name: str

    def health(self) -> dict: ...
    def start_turn(self, request: dict) -> str: ...
    def stream(self, turn_id: str) -> Iterator[AgentEvent]: ...
    def approve(self, turn_id: str, tool_call_id: str, decision: ApprovalDecision) -> None: ...
    def cancel(self, turn_id: str) -> None: ...


class EventBus(Protocol):
    """调用方持有最近已处理的游标。"""

    def publish(self, event: AgentEvent) -> None: ...
    def after(self, cursor: str, timeout: float) -> list[AgentEvent]: ...


class LLMProvider(Protocol):
    """模型能力通过聊天与事件接口暴露。"""

    def chat(self, text: str) -> str: ...
    def stream(self, text: str) -> Iterator[str]: ...


class ConfigProvider(Protocol):
    """提供一个配置项。"""

    def get(self, key: str) -> str | None: ...


class Telemetry(Protocol):
    """只接收预定义指标。"""

    def record(self, key: str, value: int) -> None: ...
