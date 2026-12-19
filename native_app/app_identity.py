"""
应用身份（M11 阶段 3 / S4）：图标路径、Qt 应用图标、Windows AppUserModelID 与探针。

所属层：桌面外壳（native_app）。
上游调用者：main.py（apply_identity）、windows.py（icon_path / probe_icon）。
下游依赖：PySide6.QtGui、ctypes（shell32/user32）、标准库。

为什么单独成文件：图标路径要同时兼容开发态（工作区）与 PyInstaller 打包态（_MEIPASS），
且 AppUserModelID 必须在 QApplication 之后、窗口显示之前设置，集中在一处最不容易漏。
"""

from __future__ import annotations

import ctypes
import json
import sys
import time
from pathlib import Path
from typing import Any

from PySide6.QtGui import QIcon

from native_app.js_console import m11_dir
from native_app.print_window import capture_hwnd

WORKSPACE = Path(__file__).resolve().parents[1]
ICON_DEV = WORKSPACE / "src" / "vivian_agent" / "ui" / "vivian-agent.ico"
APP_USER_MODEL_ID = "VivianAgent.Desktop"


def icon_path() -> str:
    """返回图标绝对路径：优先 PyInstaller 的 _MEIPASS，其次开发态工作区。"""
    frozen = getattr(sys, "_MEIPASS", None)
    if frozen:
        candidate = Path(frozen) / "vivian_agent" / "ui" / "vivian-agent.ico"
        if candidate.is_file():
            return str(candidate)
    return str(ICON_DEV)


def apply_identity(app: Any) -> None:
    """设置 AppUserModelID + 应用名 + 应用图标（必须在窗口显示前调用）。"""
    try:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_USER_MODEL_ID)
    except Exception:  # noqa: BLE001 - 非 Windows/受限环境不影响启动
        pass
    app.setApplicationName("VivianAgent")
    app.setWindowIcon(QIcon(icon_path()))


def _window_icon_probe(window: Any) -> dict[str, Any]:
    """用 Win32 消息确认窗口确实挂上了图标（任务栏/Alt+Tab 读的就是这个）。"""
    result: dict[str, Any] = {}
    try:
        hwnd = int(window.winId())
        user32 = ctypes.windll.user32
        user32.SendMessageW.restype = ctypes.c_void_p
        result["wm_geticon_big"] = int(user32.SendMessageW(hwnd, 0x007F, 1, 0) or 0)
        result["wm_geticon_small"] = int(user32.SendMessageW(hwnd, 0x007F, 0, 0) or 0)
        result["class_hicon"] = int(user32.GetClassLongPtrW(hwnd, -14) or 0)
    except Exception as error:  # noqa: BLE001 - 探针失败不影响窗口
        result["error"] = repr(error)
    return result


def probe_icon(window: Any) -> dict[str, Any]:
    """把开发态/打包态图标路径、AppUserModelID、窗口图标句柄与任务栏截图落盘。"""
    frozen = getattr(sys, "_MEIPASS", "")
    frozen_path = str(Path(frozen) / "vivian_agent" / "ui" / "vivian-agent.ico") if frozen else "(dev: no _MEIPASS)"
    data: dict[str, Any] = {
        "ts": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "dev_path": str(ICON_DEV),
        "dev_exists": ICON_DEV.is_file(),
        "frozen_base": frozen or "(dev)",
        "frozen_path": frozen_path,
        "frozen_exists": Path(frozen_path).is_file() if frozen else False,
        "app_user_model_id": "",
        "window": _window_icon_probe(window),
    }
    try:
        value = ctypes.c_wchar_p()
        ctypes.windll.shell32.GetCurrentProcessExplicitAppUserModelID(ctypes.byref(value))
        data["app_user_model_id"] = value.value or ""
    except Exception as error:  # noqa: BLE001
        data["app_user_model_id_error"] = repr(error)
    target = m11_dir() / "s4"
    target.mkdir(parents=True, exist_ok=True)
    # 任务栏自身也是窗口：用 PrintWindow 抓它，避免被前台全屏窗口挡住。
    try:
        hwnd = ctypes.windll.user32.FindWindowW("Shell_TrayWnd", None)
        if hwnd:
            capture_hwnd(int(hwnd), target / "taskbar.png")
    except Exception:  # noqa: BLE001
        pass
    # 任务栏 PrintWindow 在 DWM 下会失败；主窗口自身（含原生标题栏）可作为图标可视证据。
    try:
        capture_hwnd(int(window.winId()), target / "main-window.png")
    except Exception:  # noqa: BLE001
        pass
    (target / "icon-probe.json").write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return data
