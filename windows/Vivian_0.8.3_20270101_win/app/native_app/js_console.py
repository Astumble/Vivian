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

    def javaScriptPrompt(self, securityOrigin, msg: str, defaultValue: str) -> tuple[bool, str]:
        """只响应桌面主页面的目录选择请求，选中路径仍需由项目服务校验。"""
        from PySide6.QtCore import QUrl
        from PySide6.QtWidgets import QFileDialog
        if msg not in ("Vivian.selectProjectFolder", "Vivian.window", "Vivian.draft"):
            return super().javaScriptPrompt(securityOrigin, msg, defaultValue)
        origin = QUrl(securityOrigin)
        if (self.label != "main" or origin.scheme() != "http" or origin.host() != "127.0.0.1"
                or origin.port() != self.url().port() or self.url().host() != origin.host()):
            return False, ""
        if msg == "Vivian.draft":
            from PySide6.QtWidgets import QApplication
            room = getattr(QApplication.instance(), "vivian_room", None)
            if room and hasattr(room, "drafts"):
                action = defaultValue[:1]
                if action == "3" and hasattr(room, "switch_context"):
                    room.switch_context(defaultValue[1:129])
                elif action == "4" and hasattr(room.drafts, "sending"):
                    room.drafts.sending()
                elif action == "0" and hasattr(room.drafts, "empty"):
                    room.drafts.empty()
                elif action == "0" or room.stage:
                    room.drafts.change({"0":"clear","1":"typing","2":"text"}.get(action,"clear"),
                                       defaultValue[1:193] if action == "2" else "")
            return True, ""
        if msg == "Vivian.window":
            return self.window_action(defaultValue)
        picked = QFileDialog.getExistingDirectory(None, "选择项目所在文件夹", str(WORKSPACE.parent))
        return bool(picked), picked

    def window_action(self, action):
        """仅主窗口可操作固定的本机菜单命令。"""
        from PySide6.QtCore import QTimer
        host = self.parent()
        if action in ("Undo", "Redo", "Cut", "Copy", "Paste", "SelectAll"):
            command = getattr(QWebEnginePage.WebAction, action)
            QTimer.singleShot(0, lambda: self.triggerAction(command))
        elif action == "deepseek-key":
            # The WebEngine receives only the command acknowledgement, never the key.
            QTimer.singleShot(0, self.show_deepseek_settings)
        elif action == "close":
            QTimer.singleShot(0, host.close)
        elif action == "fullscreen":
            if host.isFullScreen():
                QTimer.singleShot(0, host.showMaximized if getattr(self, "was_maximized", False) else host.showNormal)
            else:
                self.was_maximized = host.isMaximized()
                QTimer.singleShot(0, host.showFullScreen)
        elif action.startswith("zoom:") and action[5:] in {str(i) for i in range(80, 141, 10)}:
            level = int(action[5:]) / 100
            QTimer.singleShot(0, lambda: self.setZoomFactor(level))
        else:
            return False, ""
        return True, "ok"

    def show_deepseek_settings(self):
        from key_window import KeyWindow
        dialog = getattr(self, "_settings_dialog", None)
        if dialog is None or not dialog.isVisible():
            dialog = self._settings_dialog = KeyWindow()
            dialog.show()
        dialog.raise_()
        dialog.activateWindow()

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
