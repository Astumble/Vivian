"""Single owner per Windows session. No device access during enumeration."""

from contextlib import contextmanager
import ctypes as c
from threading import Lock
import time

from native_app import inspector_feed

import numpy as np
import win32api
import win32event

from .audio import DeviceError, device


class DeviceBusy(PermissionError):
    pass


def input_failure(exc: Exception, shared: bool, received: bool) -> tuple[int, str]:
    if isinstance(exc, DeviceBusy):
        return 2, str(exc)
    if isinstance(exc, PermissionError):
        return 3, "麦克风访问被拒绝，请检查系统的桌面应用麦克风权限"
    if isinstance(exc, DeviceError):
        if exc.stage in ("Reset", "UnprepareHeader", "Close"):
            reason = 12
        else:
            reason = {2: 1, 4: 2, 7: 7, 32: 5}.get(exc.code, 7 if received else 4)
        if exc.code == 1 and exc.stage == "Open":
            return 4, "WinMM Open (1) · 系统返回通用错误，原因未确定。请检查输入设备或手动改选 WASAPI 共享"
        hint = "。可在「设备与选项」手动改选 WASAPI 共享后重试" if reason in (4, 5) else ""
        return reason, str(exc) + hint
    if isinstance(exc, TimeoutError):
        if str(exc) == "first_frame":
            return 6, "麦克风未返回首帧，请检查输入设备或改选其他通道"
        return 7, "录音中断，请检查连接后重试"
    if shared and isinstance(exc, (OSError, ValueError)):
        code = getattr(exc, "hresult", None)
        if isinstance(code, int):
            code &= 0xFFFFFFFF
        if code == 0x80070005:
            return 3, "WASAPI · 麦克风访问被拒绝（0x80070005），请检查系统的桌面应用麦克风权限"
        reason = {0x80070005: 3, 0x8889000A: 2, 0x88890008: 5,
                  0x80070490: 1, 0x88890004: 7}.get(code, 7 if received else 4)
        if isinstance(exc, ValueError) and not received:
            reason = 5
        hint = {1: "未找到默认麦克风", 2: "设备被占用", 3: "麦克风访问被拒绝",
                4: "无法启动麦克风", 5: "共享格式不支持", 7: "录音中断"}[reason]
        suffix = f"（0x{code:08X}）" if code is not None else ""
        return reason, f"WASAPI · {hint}{suffix}，请检查权限与连接，或手动改选 WinMM"
    return 13, f"采集异常（{type(exc).__name__}），请重新选择输入设备后重试"


class CaptureProgress:
    """One input attempt. Report counts only, never device identities or input."""

    def __init__(self, mode: int) -> None:
        self.mode = mode
        self.count = 0
        self.next_update = 0.
        self.closed = False
        self.lock = Lock()
        self._send("start", 0)

    def _send(self, phase: str, reason: int, **metrics: float | int) -> None:
        try:
            inspector_feed.sample("capture", phase, mode=self.mode, reason=reason, count=self.count, **metrics)
        except Exception:
            # Optional inspector availability must not affect capture or cleanup.
            pass

    def frame(self, *, ms=None, hits=None, dimension=None, score=None) -> None:
        with self.lock:
            if self.closed:
                return
            self.count += 1
            now = time.monotonic()
            if now >= self.next_update:
                metrics = {}
                if self.mode == 3 and type(ms) in (int, float) and 0 <= ms < 60000 and (
                    type(hits) is int and 0 <= hits <= 2
                ):
                    metrics.update(ms=ms, hits=hits)
                    if (hits == 1 and type(dimension) is int and 0 < dimension <= 1024
                            and type(score) in (int, float) and 0 <= score <= 1):
                        metrics.update(dimension=dimension, score=score)
                self._send("running", 0, **metrics)
                self.next_update = now + 2

    def finish(self, reason: int = 0, *, steps: int = 0, ms: int = 0) -> None:
        with self.lock:
            if not self.closed:
                self.closed = True
                if self.mode == 3 and reason and steps:
                    self._send("failed", reason, steps=steps, ms=ms)
                else:
                    self._send("failed" if reason else "stopped", reason)


class InputCaps(c.Structure):
    _fields_ = [
        ("vendor", c.c_ushort),
        ("product", c.c_ushort),
        ("version", c.c_uint),
        ("name", c.c_wchar * 32),
        ("formats", c.c_uint),
        ("channels", c.c_ushort),
        ("reserved", c.c_ushort),
    ]


def inputs() -> list[dict]:
    options = [dict(id=-1, name="系统默认 · WinMM"), dict(id=-2, name="系统默认 · WASAPI 共享")]
    for index in range(c.windll.winmm.waveInGetNumDevs()):
        caps = InputCaps()
        if not c.windll.winmm.waveInGetDevCapsW(index, c.byref(caps), c.sizeof(caps)):
            options.append(dict(id=index, name=caps.name))
    return options


@contextmanager
def lease(kind: str):
    handle = win32event.CreateEvent(None, True, False, "Local\\VivianInteraction-" + kind)
    try:
        if win32api.GetLastError() == 183:
            raise DeviceBusy("另一个 Vivian 窗口正在使用设备，请先在原窗口关闭")
        yield
    finally:
        handle.Close()


def packets(index: int, stop, enabled, trace):
    if index == -2:
        from .wasapi import SharedInput

        with SharedInput() as stream:
            trace("Start")
            while not stop.is_set() and enabled():
                chunk = stream.read()
                if chunk is None:
                    stop.wait(0.005)
                yield chunk
        trace("Close")
        return
    buffers = [c.create_string_buffer(640) for _ in range(8)]
    with device(16000, buffers, True, index=index, trace=trace) as (call, headers):
        slot = 0
        while not stop.is_set() and enabled():
            head = headers[slot]
            if not head.flags & 1:
                stop.wait(0.005)
                yield None
                continue
            count = min(320, head.used // 2)
            data = np.frombuffer(buffers[slot].raw, "<i2", count).astype(np.float32) / 32768
            head.used = 0
            call("AddBuffer", c.byref(head), c.sizeof(head))
            slot = (slot + 1) % len(headers)
            yield data if count else None
