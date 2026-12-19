"""Windows 全局热键由 RegisterHotKey 分配，退出时注销，冲突时按顺序尝试备用键。"""

from __future__ import annotations

import ctypes
import time
from ctypes import wintypes
from typing import Any, Callable

from PySide6.QtCore import QAbstractNativeEventFilter, QCoreApplication, QObject, Signal

DEFAULT_HOTKEY = "ctrl+shift+n"
# Ctrl+Shift+N 被别的程序占用时的备选（同一动作、换一组键，界面上会明说已回退）。
FALLBACK_HOTKEYS = ("ctrl+alt+n", "ctrl+alt+shift+n")
HOTKEY_ID = 0xB9A5  # 本进程内唯一的整数 id；WM_HOTKEY 用它区分是哪一个热键
WM_HOTKEY = 0x0312
MOD_ALT = 0x0001
MOD_CONTROL = 0x0002
MOD_SHIFT = 0x0004
MOD_WIN = 0x0008
MOD_NOREPEAT = 0x4000  # 按住不放只投递一次（Win7+）
DEBOUNCE_S = 0.8

_MODIFIERS = {
    "ctrl": MOD_CONTROL,
    "control": MOD_CONTROL,
    "shift": MOD_SHIFT,
    "alt": MOD_ALT,
    "win": MOD_WIN,
    "windows": MOD_WIN,
    "super": MOD_WIN,
}
_NAMED_KEYS = {
    "space": 0x20,
    "tab": 0x09,
    "enter": 0x0D,
    "esc": 0x1B,
    "escape": 0x1B,
    "home": 0x24,
    "end": 0x23,
}
_NAMED_KEYS.update({f"f{number}": 0x6F + number for number in range(1, 13)})


def parse_hotkey(spec: str) -> tuple[int, int]:
    """
    把 "ctrl+shift+n" 这样的可读热键解析成 (修饰键位掩码, 虚拟键码)。

    参数：
        spec: 形如 "ctrl+shift+n" / "alt+f5" 的字符串（大小写不敏感）。

    返回：
        (modifiers, virtual_key)：可直接交给 RegisterHotKey。

    异常：
        ValueError: 语法不合法（缺修饰键、未知修饰键、未知按键）。
                    刻意要求至少一个修饰键 —— 否则会吞掉用户正常打字。
    """
    parts = [part.strip().lower() for part in str(spec or "").split("+") if part.strip()]
    if not parts:
        raise ValueError("热键不能为空")
    key = parts[-1]
    modifiers = 0
    for part in parts[:-1]:
        if part not in _MODIFIERS:
            raise ValueError(f"未知修饰键: {part}")
        modifiers |= _MODIFIERS[part]
    if not modifiers:
        raise ValueError("至少需要一个修饰键（否则会吞掉普通按键）")
    if key in _NAMED_KEYS:
        virtual_key = _NAMED_KEYS[key]
    elif len(key) == 1 and key.isalnum():
        virtual_key = ord(key.upper())
    else:
        raise ValueError(f"不支持的按键: {key}")
    return modifiers, virtual_key


def _user32() -> Any:
    """取 user32 句柄（use_last_error 才能拿到真实 Win32 错误码）。"""
    if not hasattr(ctypes, "WinDLL"):
        raise OSError("当前平台不支持 Windows 全局热键")
    return ctypes.WinDLL("user32", use_last_error=True)


class Win32Backend:
    """Win32 RegisterHotKey 的薄封装（只在这里碰 user32，测试可注入假句柄）。"""

    def __init__(self, loader: Callable[[], Any] | None = None) -> None:
        """
        参数：
            loader: 取 user32 的函数（默认 _user32；测试注入假对象）。
        """
        self._loader = loader or _user32
        self._user32: Any = None

    def register(self, hotkey_id: int, modifiers: int, virtual_key: int) -> tuple[bool, str]:
        """注册全局热键；返回 (成功?, 失败原因)。"""
        try:
            self._user32 = self._loader()
            ctypes.set_last_error(0)
            ok = bool(self._user32.RegisterHotKey(None, hotkey_id, modifiers | MOD_NOREPEAT, virtual_key))
        except Exception as error:  # noqa: BLE001 - 平台/权限问题统一转失败原因
            return False, f"{type(error).__name__}: {error}"
        if ok:
            return True, ""
        return False, f"RegisterHotKey 失败（win32 error {ctypes.get_last_error()}）"

    def unregister(self, hotkey_id: int) -> None:
        """注销热键（幂等；失败不抛，进程退出时 OS 也会回收）。"""
        try:
            if self._user32 is not None:
                self._user32.UnregisterHotKey(None, hotkey_id)
        except Exception:  # noqa: BLE001 - 退出路径不抛
            pass
        self._user32 = None


def message_address(message: Any) -> int:
    """把 Qt 传来的原生消息指针转成整数地址（sip.voidptr 或 int 都能处理）。"""
    if message is None:
        raise TypeError("原生消息为空")
    if hasattr(message, "__int__"):
        return message.__int__()
    return int(message)


class HotkeyEventFilter(QAbstractNativeEventFilter):
    """Qt 原生事件过滤器：从 Windows 消息队列里认出 WM_HOTKEY 并回调管理者。"""

    def __init__(self, manager: "HotkeyManager") -> None:
        super().__init__()
        self.manager = manager

    def nativeEventFilter(self, event_type: Any, message: Any) -> tuple[bool, int]:  # noqa: N802 - Qt 覆盖
        """识别 WM_HOTKEY；命中返回 (True, 0) 表示已处理，不再往下传。"""
        try:
            win_message = wintypes.MSG.from_address(message_address(message))
        except Exception:  # noqa: BLE001 - 非 Win32 消息：交给别的过滤器
            return False, 0
        if win_message.message == WM_HOTKEY and int(win_message.wParam) == self.manager.hotkey_id:
            self.manager.fire()
            return True, 0
        return False, 0


class HotkeyManager(QObject):
    """
    全局热键管理器：使用 Win32 RegisterHotKey。

    对外只有三件事：start() 拿状态、stop() 注销、triggered 信号表示"用户按了"。
    """

    triggered = Signal()

    def __init__(
        self,
        spec: str = DEFAULT_HOTKEY,
        *,
        fallbacks: tuple[str, ...] = FALLBACK_HOTKEYS,
        backend: Win32Backend | None = None,
        parent: QObject | None = None,
    ) -> None:
        """
        参数：
            spec: 首选热键（默认 Ctrl+Shift+N）。
            fallbacks: 首选注册失败时依次尝试的备选热键。
            backend: 注入的 Win32 形后端（测试用）。
            parent: Qt 父对象。
        """
        super().__init__(parent)
        self.requested = spec
        self.fallbacks = tuple(fallbacks)
        self.hotkey_id = HOTKEY_ID
        self._injected = backend is not None
        self._backend: Win32Backend | None = backend
        self._backend_name = ""
        self._active_spec = ""
        self._event_filter: HotkeyEventFilter | None = None
        self._last_fire = 0.0
        self._status: dict[str, Any] = {"ok": False, "reason": "未启动"}

    # ---------- 状态 ----------
    @property
    def status(self) -> dict[str, Any]:
        """最近一次 start() 的结果（给日志/界面用，不重新探测）。"""
        return dict(self._status)

    @property
    def active_spec(self) -> str:
        """真正注册成功的热键字符串（失败时为空串）。"""
        return self._active_spec

    # ---------- 生命周期 ----------
    def start(self) -> dict[str, Any]:
        """
        尝试注册热键（幂等：已注册就先注销再重来）。

        返回：
            {ok, backend, spec, requested, fallback, reason?}

        """
        self.stop()
        backend = self._backend if self._injected else Win32Backend()
        self._backend = backend
        self._backend_name = "injected" if self._injected else "win32"
        reasons: list[str] = []
        for candidate in (self.requested, *self.fallbacks):
            try:
                modifiers, virtual_key = parse_hotkey(candidate)
            except ValueError as error:
                reasons.append(f"{candidate}: {error}")
                continue
            ok, reason = backend.register(self.hotkey_id, modifiers, virtual_key)
            if ok:
                self._backend_name = "injected" if self._injected else "win32"
                self._active_spec = candidate
                self._install_filter()
                self._status = {
                    "ok": True,
                    "backend": "injected" if self._injected else "win32-registerhotkey",
                    "spec": candidate,
                    "requested": self.requested,
                    "fallback": candidate != self.requested,
                }
                return self._status
            reasons.append(f"{candidate}: {reason}")
        self._status = {
            "ok": False,
            "backend": "none",
            "requested": self.requested,
            "reason": "；".join(reasons) or "没有候选热键",
        }
        return self._status

    def _install_filter(self) -> None:
        """把原生事件过滤器装到当前 Qt 应用（没有应用时跳过，测试可直接调过滤器）。"""
        application = QCoreApplication.instance()
        if application is None or self._event_filter is not None:
            return
        self._event_filter = HotkeyEventFilter(self)
        application.installNativeEventFilter(self._event_filter)

    def stop(self) -> None:
        """注销热键并移除事件过滤器（退出时调用；重复调用安全）。"""
        application = QCoreApplication.instance()
        if self._event_filter is not None and application is not None:
            application.removeNativeEventFilter(self._event_filter)
        self._event_filter = None
        if self._backend is not None:
            try:
                if self._backend_name in ("win32", "injected"):
                    self._backend.unregister(self.hotkey_id)  # type: ignore[union-attr]
            except Exception:  # noqa: BLE001 - 退出路径不抛
                pass
        if not self._injected:
            self._backend = None
        self._backend_name = ""
        self._active_spec = ""
        self._status = {"ok": False, "reason": "已注销"}

    # ---------- 触发 ----------
    def fire(self) -> None:
        """用户按下热键：防抖后发 triggered 信号（按住不放不会连开两扇窗）。"""
        now = time.monotonic()
        if now - self._last_fire < DEBOUNCE_S:
            return
        self._last_fire = now
        self.triggered.emit()


def foreground_window_title() -> str:
    """
    读当前前台窗口标题（"用户按下热键时人在哪个应用"的验收证据）。

    返回：
        标题字符串；没有前台窗口/平台不支持时返回空串（读不到不算错误）。
    """
    try:
        user32 = _user32()
        hwnd = user32.GetForegroundWindow()
        if not hwnd:
            return ""
        length = int(user32.GetWindowTextLengthW(hwnd))
        buffer = ctypes.create_unicode_buffer(max(length + 1, 2))
        user32.GetWindowTextW(hwnd, buffer, len(buffer))
        return buffer.value
    except Exception:  # noqa: BLE001 - 证据收集失败不许影响热键动作
        return ""


def post_thread_hotkey(hotkey_id: int = HOTKEY_ID) -> bool:
    """
    仅测试/自检用：向当前线程的消息队列投递一条 WM_HOTKEY。

    为什么能当证据：RegisterHotKey 在真实按键时做的事就是"OS 把 WM_HOTKEY 投递给注册线程"，
    所以 PostThreadMessageW 走的是同一条消息泵 + 同一个原生事件过滤器，只是不发真实按键
    （沙箱里合成键盘输入进不了 OS 输入队列，阶段 0 已实测）。

    返回：
        True = 投递成功；False = 投递失败或当前平台没有 Win32。
    """
    if not hasattr(ctypes, "WinDLL"):
        return False
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    thread_id = kernel32.GetCurrentThreadId()
    return bool(user32.PostThreadMessageW(thread_id, WM_HOTKEY, hotkey_id, 0))
