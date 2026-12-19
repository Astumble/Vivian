"""
M11 阶段 0：把 QWebEngine 的 JS console 消息落盘，让白屏/交互失效的根因先"可见"。

所属层：桌面外壳（native_app）。
上游调用者：windows.py 的 MainWindow / NoteWindow。
下游依赖：PySide6.QtWebEngineCore（QWebEnginePage）。

为什么需要它（M11 根因）：
    QWebEngineView 里的 JS 报错默认只写到调试控制台；我们用 pythonw/--windowed 启动时
    根本看不到，导致"页签点了没反应"只能靠猜。这里重写 javaScriptConsoleMessage，
    把 level / message / line / source 追加到 .m11-tmp/js-console-<label>.log。

日志格式（一行一条，便于 grep 与贴证据）：
    2026-10-19T13:30:00 [error] http://127.0.0.1:18700/app/notes.js:142 Uncaught TypeError: ...
"""

from __future__ import annotations

import datetime
import os
from pathlib import Path

from PySide6.QtWebEngineCore import QWebEnginePage
from PySide6.QtGui import QDesktopServices

WORKSPACE = Path(os.environ.get("FUSION_WORKSPACE", Path(__file__).resolve().parents[1]))
M11_DIR = WORKSPACE / ".m11-tmp"

_LEVEL_NAMES = {0: "info", 1: "warning", 2: "error"}


def m11_dir() -> Path:
    """返回并确保 .m11-tmp/ 存在（证据目录，被 .gitignore 忽略）。"""
    M11_DIR.mkdir(parents=True, exist_ok=True)
    return M11_DIR


class LoggedPage(QWebEnginePage):
    """带 JS console 落盘的页面：每个窗口一个 label（main / note-<id>）。"""

    def __init__(self, label: str, parent=None) -> None:  # noqa: ANN001 - Qt parent
        super().__init__(parent)
        from native_app.session import install
        install(self)
        self.loadingChanged.connect(self.log_loading)
        self.label = label or "page"
        if self.label == "main":
            self.newWindowRequested.connect(self.open_external_link)
        self.renderProcessTerminated.connect(self.log_renderer_exit)
        self.log_path = m11_dir() / ("js-console-" + self.label + ".log")
        # 正向标记：证明 LoggedPage 确实被构造（否则"没有 console 日志"可能是钩子没装上）。
        try:
            with (m11_dir() / "loggedpage-init.log").open("a", encoding="utf-8") as handle:
                handle.write(self.label + "\n")
        except OSError:
            pass

    def open_external_link(self, request):
        url = request.requestedUrl()
        if (request.isUserInitiated() and url.scheme() in ("http", "https")
                and url.host() and url.host() != self.url().host()):
            QDesktopServices.openUrl(url)

    def log_renderer_exit(self, status, code):
        import logging
        logging.getLogger("pyside").error("renderer exit %s %s %s", self.label, status, code)

    def log_loading(self, info):
        if info.status().name == "LoadFailedStatus":
            import logging
            logging.getLogger("pyside").warning("page load %s %s %s", self.label, info.errorCode(), info.errorString())

    def javaScriptConsoleMessage(self, level, message, line, source):  # noqa: N802 - Qt override
        """重写 Qt 回调：不弹窗、不抛错，只追加落盘（写失败也不影响界面）。"""
        try:
            stamp = datetime.datetime.now().strftime("%Y-%m-%dT%H:%M:%S")
            # Qt6 的 level 是枚举，不能直接 int()；取 .value 再映射（否则回调抛错被 Qt 吞掉）。
            raw_level = getattr(level, "value", level)
            name = _LEVEL_NAMES.get(raw_level, str(level))
            with self.log_path.open("a", encoding="utf-8") as handle:
                handle.write(f"{stamp} [{name}] {source}:{line} {message}\n")
        except OSError:
            pass
