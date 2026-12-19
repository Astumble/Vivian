"""
全局热键单元测试：解析、Win32 注册封装、WM_HOTKEY 消息识别、防抖与失败路径。

所属层：测试（tests_ours）。
说明：
  不注册真实全局热键、不依赖真实键盘 —— 用假 user32 记录调用参数，
  再用 ctypes 构造 MSG 直接喂给 Qt 原生事件过滤器，验证"消息→回调"这一段。
  真实外壳的端到端自检在 native_app/main.py 的 M9_HOTKEY_SELFTEST 里（见 m9-verification.md）。
"""

from __future__ import annotations

import ctypes
from ctypes import wintypes

import pytest

from native_app.windows import hotkey_window_position
from native_app.hotkey import (
    MOD_ALT,
    MOD_CONTROL,
    MOD_NOREPEAT,
    MOD_SHIFT,
    WM_HOTKEY,
    HotkeyEventFilter,
    HotkeyManager,
    Win32Backend,
    foreground_window_title,
    message_address,
    parse_hotkey,
)


class _FakeUser32:
    """假的 user32：记录 RegisterHotKey/UnregisterHotKey 的实参，并按脚本决定成功与否。"""

    def __init__(self, results: list[bool] | None = None) -> None:
        self.results = list(results or [True])
        self.registered: list[tuple] = []
        self.unregistered: list[int] = []

    def _next(self) -> bool:
        if len(self.results) > 1:
            return self.results.pop(0)
        return self.results[0]

    def RegisterHotKey(self, hwnd, hotkey_id, modifiers, virtual_key):  # noqa: N802 - 模拟 Win32 名字
        self.registered.append((hwnd, hotkey_id, modifiers, virtual_key))
        return self._next()

    def UnregisterHotKey(self, hwnd, hotkey_id):  # noqa: N802
        self.unregistered.append(hotkey_id)
        return True


def _backend(results: list[bool] | None = None) -> tuple[Win32Backend, _FakeUser32]:
    """构造一个接假 user32 的 Win32 后端。"""
    fake = _FakeUser32(results)
    return Win32Backend(loader=lambda: fake), fake


def test_parse_ctrl_shift_n() -> None:
    """Ctrl+Shift+N → (MOD_CONTROL|MOD_SHIFT, 'N' 的虚拟键码)。"""
    modifiers, virtual_key = parse_hotkey("ctrl+shift+n")
    assert modifiers == MOD_CONTROL | MOD_SHIFT
    assert virtual_key == ord("N")


def test_parse_alt_f5() -> None:
    """功能键也能解析：Alt+F5 → (MOD_ALT, VK_F5=0x74)。"""
    modifiers, virtual_key = parse_hotkey("alt+f5")
    assert modifiers == MOD_ALT
    assert virtual_key == 0x74


@pytest.mark.parametrize("spec", ["n", "ctrl+shift", "hyper+n", "ctrl+shift+spacebar"])
def test_parse_rejects_bad_specs(spec: str) -> None:
    """反例：没有修饰键 / 未知修饰键 / 未知按键都必须抛 ValueError（不吞普通按键）。"""
    with pytest.raises(ValueError):
        parse_hotkey(spec)


def test_win32_backend_register_and_unregister() -> None:
    """注册时带上 MOD_NOREPEAT，注销时用同一个 id。"""
    backend, fake = _backend([True])
    ok, reason = backend.register(0x1234, MOD_CONTROL | MOD_SHIFT, ord("N"))
    assert ok is True and reason == ""
    assert fake.registered == [(None, 0x1234, MOD_CONTROL | MOD_SHIFT | MOD_NOREPEAT, ord("N"))]
    backend.unregister(0x1234)
    assert fake.unregistered == [0x1234]


def test_win32_backend_reports_failure_reason() -> None:
    """反例：RegisterHotKey 返回 False 时必须给出失败原因（不静默）。"""
    backend, _fake = _backend([False])
    ok, reason = backend.register(1, MOD_CONTROL, ord("N"))
    assert ok is False
    assert "RegisterHotKey" in reason


def test_manager_registers_requested_hotkey() -> None:
    """首选热键注册成功：backend/spec/fallback 三个字段都要如实回报。"""
    backend, fake = _backend([True])
    manager = HotkeyManager(backend=backend)
    status = manager.start()
    assert status["ok"] is True
    assert status["spec"] == "ctrl+shift+n"
    assert status["fallback"] is False
    assert manager.active_spec == "ctrl+shift+n"
    assert len(fake.registered) == 1
    manager.stop()
    assert fake.unregistered == [manager.hotkey_id]


def test_manager_falls_back_when_first_hotkey_taken() -> None:
    """首选被占用时自动回退到 ctrl+alt+n，并把 fallback=True 说出来。"""
    backend, fake = _backend([False, True])
    manager = HotkeyManager(backend=backend)
    status = manager.start()
    assert status["ok"] is True
    assert status["spec"] == "ctrl+alt+n"
    assert status["fallback"] is True
    assert [call[3] for call in fake.registered] == [ord("N"), ord("N")]


def test_two_running_versions_leave_a_third_global_key() -> None:
    from native_app.hotkey_notice import describe
    backend, fake = _backend([False, False, True])
    manager = HotkeyManager(backend=backend)
    try:
        result = manager.start()
        assert result["spec"] == "ctrl+alt+shift+n" and result["fallback"]
        assert fake.registered[-1][2] == MOD_NOREPEAT | MOD_CONTROL | MOD_ALT | MOD_SHIFT
        assert "Ctrl+Alt+Shift+N" in describe(result)
    finally:
        manager.stop()
    assert fake.unregistered == [manager.hotkey_id]


def test_manager_reports_total_failure() -> None:
    """反例：所有候选都失败 → ok=False，active_spec 为空，原因里保留所有候选。"""
    backend, _fake = _backend([False, False])
    manager = HotkeyManager(backend=backend)
    status = manager.start()
    assert status["ok"] is False
    from native_app.hotkey_notice import describe
    assert "Ctrl+N" in describe(status)
    assert "keyboard" not in describe(status) and "RegisterHotKey" not in describe(status)
    assert "ctrl+alt+shift+n" in status["reason"]
    assert manager.active_spec == ""
    assert "ctrl+shift+n" in status["reason"] and "ctrl+alt+n" in status["reason"]


def test_fire_is_debounced() -> None:
    """按住不放/连点只触发一次（防抖窗口内的第二次 fire 被丢掉）。"""
    backend, _fake = _backend([True])
    manager = HotkeyManager(backend=backend)
    manager.start()
    seen: list[int] = []
    manager.triggered.connect(lambda: seen.append(1))
    manager.fire()
    manager.fire()
    assert len(seen) == 1
    manager._last_fire = 0.0  # 模拟过了防抖窗口
    manager.fire()
    assert len(seen) == 2
    manager.stop()


def test_event_filter_matches_wm_hotkey() -> None:
    """Qt 原生事件过滤器：wParam 等于我们的 id 的 WM_HOTKEY 才算命中。"""
    backend, _fake = _backend([True])
    manager = HotkeyManager(backend=backend)
    manager.start()
    seen: list[int] = []
    manager.triggered.connect(lambda: seen.append(1))
    event_filter = HotkeyEventFilter(manager)
    message = wintypes.MSG()
    message.message = WM_HOTKEY
    message.wParam = manager.hotkey_id
    handled, result = event_filter.nativeEventFilter(b"windows_generic_MSG", ctypes.addressof(message))
    assert handled is True and result == 0
    message.wParam = manager.hotkey_id + 1
    handled, _result = event_filter.nativeEventFilter(b"windows_generic_MSG", ctypes.addressof(message))
    assert handled is False
    message.message = 0x0100  # WM_KEYDOWN：不该被我们吃掉
    message.wParam = manager.hotkey_id
    handled, _result = event_filter.nativeEventFilter(b"windows_generic_MSG", ctypes.addressof(message))
    assert handled is False
    assert len(seen) == 1
    manager.stop()


def test_hotkey_window_position_centers_when_cursor_invalid() -> None:
    """光标坐标无效（0,0，沙箱/远程桌面常见）→ 窗口居中，而不是堆在屏幕角落。"""
    x, y = hotkey_window_position((0, 0), (0, 0, 1920, 1080))
    assert (x, y) == ((1920 - 440) // 2, (1080 - 400) // 2)


def test_hotkey_window_position_offsets_and_cascades() -> None:
    """正常光标 → 右下方偏移；连按多个 → 小幅级联，不完全重叠。"""
    first = hotkey_window_position((300, 200), (0, 0, 1920, 1080), index=0)
    second = hotkey_window_position((300, 200), (0, 0, 1920, 1080), index=2)
    assert first == (328, 228)
    assert second == (328 + 48, 228 + 48)


def test_hotkey_window_position_clamps_into_screen() -> None:
    """光标贴近右下角 → 夹回可用区域，窗口不会有一半跑到屏幕外。"""
    x, y = hotkey_window_position((1900, 1050), (100, 50, 1920, 1080))
    assert x == 100 + 1920 - 440
    assert y == 50 + 1080 - 400


def test_foreground_window_title_is_always_a_string() -> None:
    """验收证据用：前台窗口标题拿不到时返回空串，绝不抛异常（不许让热键动作因取标题失败）。"""
    title = foreground_window_title()
    assert isinstance(title, str)


def test_message_address_accepts_int() -> None:
    """原生消息指针既可能是 sip.voidptr 也可能是 int：两种都要能转成地址。"""
    assert message_address(1234) == 1234
    with pytest.raises(TypeError):
        message_address(None)
