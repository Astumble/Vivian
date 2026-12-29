"""Limit optional synthesis using aggregate Windows counters, without a polling thread."""

import ctypes
import threading
import time


def _tick():
    idle, kernel, user = (ctypes.c_ulonglong() for _ in range(3))
    try:
        ok = ctypes.windll.kernel32.GetSystemTimes(
            ctypes.byref(idle), ctypes.byref(kernel), ctypes.byref(user)
        )
    except (AttributeError, OSError):
        return None
    if ok:
        return time.monotonic(), idle.value, kernel.value + user.value


class ForecastBudget:
    """Admission control applies only to optional forecasts, never to confirmed replies."""

    def __init__(self):
        self.lock = threading.Lock()
        self.last = _tick()
        self.cpu = None
        self.report = {}

    def sample(self):
        import win32api

        memory = win32api.GlobalMemoryStatusEx()["AvailPhys"] // 1048576
        now = _tick()
        with self.lock:
            if now and self.last and 0.2 <= now[0] - self.last[0] <= 60:
                ticks = now[2] - self.last[2]
                if ticks > 0:
                    self.cpu = min(1, max(0, 1 - (now[1] - self.last[1]) / ticks))
            elif not (now and self.last) or now[0] - self.last[0] > 60:
                self.cpu = None
            if now and (not self.last or now[0] - self.last[0] >= 0.2):
                self.last = now
            return memory, self.cpu

    def evaluate(self, requested, available, cpu, *, loaded):
        limit = min(4, max(0, requested))
        reason = "按预测偏好排队"
        if available < (768 if loaded else 1536):
            limit, reason = 0, "可用内存不足，跳过本轮预生成"
        elif available < 3072 or cpu is not None and cpu >= 0.85:
            limit, reason = min(1, limit), "设备繁忙，仅考虑第一候选"
        self.report = dict(
            limit=limit,
            available_mib=available,
            cpu_percent=None if cpu is None else round(cpu * 100, 1),
            reason=reason,
        )
        return limit

    def limit(self, requested, *, loaded):
        try:
            return self.evaluate(requested, *self.sample(), loaded=loaded)
        except (ImportError, OSError, RuntimeError, KeyError):
            # Counter access is optional. Never fail the calling conversation.
            self.report = dict(limit=min(1, requested), reason="未取得设备负载，仅考虑第一候选")
            return min(1, requested)
