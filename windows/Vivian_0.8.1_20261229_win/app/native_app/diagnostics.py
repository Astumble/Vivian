"""
验证/诊断辅助：窗口抓图与 JS 注入（生产不设置对应环境变量就不会触发）。

所属层：桌面外壳（native_app）。
上游调用者：main.py（M9_CAPTURE_DIR / M9_CAPTURE_TIMES / M9_SPLASH_CAPTURE_DIR / M9_JS_AFTER_LOAD）。
下游依赖：PySide6 窗口对象（鸭子类型）、标准库 Path / logging。

为什么要单独成文件：main.py 负责编排（服务/热键/窗口生命周期），
  抓图与注入只是"取证工具"，拆开后 main.py 能守住 CODE-STANDARD R1（<=400 行）。
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

LOG = logging.getLogger("pyside")


def capture_windows(main_window: Any, note_windows: dict[str, Any], capture_dir: str, suffix: str = "") -> int:
    """
    把主窗口与全部笔记浮窗抓成 PNG（grab 包含 WebEngine 内容）。

    参数：
        main_window: Qt 主窗口（有 grab()）。
        note_windows: {note_id: NoteWindow}。
        capture_dir: 输出目录。
        suffix: 文件名后缀（多时点截图用，如 "-4000"）。

    返回：
        抓到的笔记窗口数量。
    """
    target = Path(capture_dir)
    target.mkdir(parents=True, exist_ok=True)
    main_window.grab().save(str(target / ("main" + suffix + ".png")))
    for note_id, window in note_windows.items():
        window.grab().save(str(target / ("note-" + note_id + suffix + ".png")))
    count = len(note_windows)
    (target / ("capture-done" + suffix + ".txt")).write_text(str(count), encoding="utf-8")
    LOG.info("capture-done dir=%s suffix=%s notes=%d", target, suffix, count)
    return count


def run_js_file(view: Any, path: str) -> None:
    """把一段 JS 文件注入主窗口页面（验证脚本用）；读文件失败只记日志。"""
    try:
        script = Path(path).read_text(encoding="utf-8")
    except OSError as error:
        LOG.warning("run js file failed: %s", error)
        return
    view.page().runJavaScript(script)
    LOG.info("js-after-load file=%s bytes=%d", path, len(script))
