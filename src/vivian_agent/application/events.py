"""进程内事件流，工作区独立周期，断线时按事件编号恢复。"""
import json
import time
import uuid
from collections import deque
from threading import Condition


class Buffer:
    """按时间、序号和 UTF-8 体积限制保留窗口。"""

    def __init__(self, count=10000, seconds=1800, size=32 * 1024 * 1024, clock=time.monotonic):
        """测试可以注入时钟。"""
        self.count, self.seconds, self.size = count, seconds, size
        self.clock = clock
        self.epoch = uuid.uuid4().hex
        self.cond = Condition()
        self.used = self.last = 0
        self.items: deque[tuple[float, int, bytes]] = deque()
        self.closed = False

    @property
    def cursor(self) -> str:
        """当前周期和最后编号同时标识恢复位置。"""
        return f"{self.epoch}:{self.last}"

    def prune(self) -> None:
        """在锁内淘汰最老事件。"""
        while self.items and (self.used > self.size or len(self.items) > self.count
                              or self.items[0][0] <= self.clock() - self.seconds):
            self.used -= self.items.popleft()[1]

    def publish(self, event: dict) -> None:
        """分配唯一编号并唤醒订阅者。"""
        with self.cond:
            self.last += 1
            raw = json.dumps(dict(event, event_id=self.cursor), ensure_ascii=False).encode()
            self.items.append((self.clock(), len(raw), raw))
            self.used += len(raw)
            self.prune()
            self.cond.notify_all()

    def after(self, cursor: str, timeout: float = 15) -> list[dict]:
        """原子地切换历史补发和实时等待，慢客户端分批取回。"""
        epoch, _, number = cursor.partition(":")
        if epoch != self.epoch or not number.isascii() or not number.isdecimal() or len(number) > 20:
            raise ValueError("EVENT_CURSOR_EXPIRED")
        pos = int(number)
        with self.cond:
            if pos == self.last and timeout and not self.closed:
                self.cond.wait_for(lambda: self.last != pos or self.closed, timeout)
            self.prune()
            first = self.last - len(self.items)
            if not first <= pos <= self.last:
                raise ValueError("EVENT_CURSOR_EXPIRED")
            start = pos - first
            return [json.loads(self.items[i][2]) for i in range(start, min(start + 128, len(self.items)))]
