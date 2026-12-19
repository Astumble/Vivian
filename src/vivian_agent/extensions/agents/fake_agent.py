"""离线智能体演示事件、工具及取消，输入仅在内存中处理。"""
from collections.abc import Iterator


def run(job, request: dict) -> None:
    """故意分段输出，用户能在中途取消，不接触真实模型。"""
    for part in ["离线演练。", "收到任务，", "准备统计输入长度。"]:
        job.pause(0.45)
        job.emit("TextDelta", text=part)
    count = job.tools.call(job, "count_chars", {"text": request["prompt"]})
    job.emit("TextDelta", text="已拒绝统计。" if count is None else f"共 {count} 个字符。")


class EchoProvider:
    """离线模型协议替身。"""

    def chat(self, text: str) -> str:
        """返回输入，便于核对。"""
        return text

    def stream(self, text: str) -> Iterator[str]:
        """依次产生单个字符。"""
        yield from text
