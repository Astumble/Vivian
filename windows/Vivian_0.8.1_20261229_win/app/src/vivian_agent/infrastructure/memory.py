"""给扩展开发者的内存配置与遥测替身。"""
from collections import Counter


class MemoryConfig:
    """只返回注入的测试配置，避免读取宿主。"""
    def __init__(self, settings):
        self.settings = dict(settings)

    def get(self, key: str) -> str | None:
        return self.settings.get(key)


class MemoryTelemetry:
    """按指标名汇总，不记录请求内容。"""
    def __init__(self):
        self.counters: Counter[str] = Counter()

    def record(self, key: str, value: int) -> None:
        self.counters[key] += value
