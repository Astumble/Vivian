"""
PySide6 窗口层：主工作台窗口 + 每个笔记一个独立无边框窗口。

所属层：桌面外壳（native_app）。
上游调用者：main.py 的 ShellController。
下游依赖：PySide6.QtWebEngineWidgets、QtWidgets；后端 18700 的 HTTP。

M11 阶段 1（S1 白屏修复）：
    根因 = NoteWindow 组合了 WA_TranslucentBackground + 无边框 + QGraphicsDropShadowEffect，
    包住 QWebEngineView 后 WebEngine 的合成被破坏，首帧不提交，必须手动拉伸才出现。
    修法 = 不透明窗口（去掉半透明）、不加阴影、用原生区域裁切圆角；
    loadFinished 后保留一次无感重排作为兜底（主修是前两条）。
"""

from __future__ import annotations

import os
import time
from pathlib import Path
from typing import Any

from PySide6.QtCore import QPoint, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QIcon, QPainterPath, QRegion
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QPushButton,
    QVBoxLayout,
    QWidget,
)
from PySide6.QtWebEngineWidgets import QWebEngineView

from native_app import resize_handles
from native_app.app_identity import apply_identity, icon_path, probe_icon
from native_app.js_console import LoggedPage
from native_app.m11_probes import schedule_note_probes

# 与 service.PORT 用同一个环境变量：隔离验证时可把外壳指向临时服务（默认仍是 18700）。
from vivian_agent.config import SERVICE_URL
APP_BASE = SERVICE_URL + "/"

NOTE_WINDOW_W = 440
NOTE_WINDOW_H = 400
HOTKEY_OFFSET = 28
HOTKEY_CASCADE = 24


def hotkey_window_position(
    cursor: tuple[int, int],
    screen: tuple[int, int, int, int],
    *,
    index: int = 0,
    window: tuple[int, int] = (NOTE_WINDOW_W, NOTE_WINDOW_H),
) -> tuple[int, int]:
    """
    算出热键新建的笔记浮窗应该出现在哪（并保证整个窗口落在屏幕可用区域内）。

    参数：
        cursor: 鼠标位置 (x, y)；沙箱/远程桌面里可能读到 (0,0)，视为"无效"。
        screen: 主屏可用区域 (x, y, w, h)。
        index: 本次是第几个热键笔记（用于小幅级联，连按不会完全重叠）。
        window: 浮窗尺寸 (w, h)。

    返回：
        (x, y)：窗口左上角坐标。

    为什么不能只用鼠标位置：验收时实测连按热键会把窗口堆在屏幕角落（光标坐标在这套
    沙箱/多桌面环境里不可靠）；所以"光标无效就居中 + 一律夹回可用区域 + 级联偏移"。
    """
    screen_x, screen_y, screen_w, screen_h = screen
    window_w, window_h = window
    cursor_x, cursor_y = cursor
    if cursor_x <= 0 and cursor_y <= 0:
        x = screen_x + (screen_w - window_w) // 2
        y = screen_y + (screen_h - window_h) // 2
    else:
        x = cursor_x + HOTKEY_OFFSET
        y = cursor_y + HOTKEY_OFFSET
    step = index % 5
    x += step * HOTKEY_CASCADE
    y += step * HOTKEY_CASCADE
    max_x = screen_x + max(0, screen_w - window_w)
    max_y = screen_y + max(0, screen_h - window_h)
    return max(screen_x, min(x, max_x)), max(screen_y, min(y, max_y))


def loading_html(message: str = "正在启动内服务与宿主，请稍等…") -> str:
    """主窗口/笔记窗口加载期间的本地 HTML（不依赖网络）。"""
    return (
        "<!doctype html><meta charset='utf-8'>"
        "<style>body{font:14px/1.6 'Segoe UI',sans-serif;margin:32px;color:#1f2328}"
        "h1{font-size:17px}</style><h1>VivianAgent 工作台</h1><p>" + message + "</p>"
    )


class MainWindow(QMainWindow):
    """主工作台窗口（QWebEngineView 指向 18700）。"""

    closed = Signal()

    def __init__(self) -> None:
        super().__init__()
        # M11 阶段 3：AppUserModelID + 应用图标（任务栏按应用归组，不显示 python 图标）。
        apply_identity(QApplication.instance())
        self.setWindowTitle("VivianAgent 0.8.3 工作台")
        self.setWindowIcon(QIcon(icon_path()))
        self.resize(1440, 900)
        self.view = QWebEngineView(self)
        self.setCentralWidget(self.view)
        # M11 阶段 0：主窗口也接 JS console 落盘（label=main），否则页面报错不可见。
        self.page = LoggedPage("main", self)
        self.page.setBackgroundColor(QColor("#ffffff"))
        self.view.setPage(self.page)
        self.view.setHtml(loading_html())
        self._closing = False

    def showEvent(self, event: Any) -> None:  # noqa: N802 - Qt override
        """窗口显示后（可选）采图标证据：路径 / AppUserModelID / 窗口图标句柄 / 任务栏截图。"""
        super().showEvent(event)
        if os.environ.get("M11_ICON_PROBE") == "1":
            QTimer.singleShot(800, lambda: probe_icon(self))

    def closeEvent(self, event: Any) -> None:  # noqa: N802 - Qt override
        """主窗口关闭时通知控制器关闭全部浮窗并退出。"""
        if not self._closing:
            self._closing = True
            self.closed.emit()
        event.accept()


class _TitleBar(QWidget):
    """可拖动的无边框标题栏（关闭按钮只关窗，不删笔记）。"""

    def __init__(self, owner: "NoteWindow", title: str) -> None:
        super().__init__()
        self.owner = owner
        self._drag_start: QPoint | None = None
        self.setFixedHeight(38)
        self.setStyleSheet("color:#393957;font-family:'Microsoft YaHei UI','Microsoft YaHei','Segoe UI';")
        row = QHBoxLayout(self)
        row.setContentsMargins(9, 3, 4, 1)
        row.setSpacing(6)
        icon = QLabel()
        icon.setPixmap(owner.windowIcon().pixmap(20, 20))
        row.addWidget(icon)
        label = self.label = QLabel(title)
        label.setMinimumWidth(0)
        label.setStyleSheet("font-weight:600;font-size:12px;background:transparent;")
        row.addWidget(label, 1)
        close = QPushButton("×")
        close.setFixedSize(26, 26)
        close.setAccessibleName("关闭浮窗")
        close.setFlat(True)
        close.setStyleSheet("QPushButton{border:0;font-size:16px;color:#636481;background:transparent;}QPushButton:hover{background:#e3e2f4;border-radius:13px;}")
        close.clicked.connect(owner.close)
        row.addWidget(close)

    def mousePressEvent(self, event: Any) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            window = self.owner.windowHandle()
            self._drag_start = None
            if window is None or not window.startSystemMove():
                self._drag_start = event.globalPosition().toPoint() - self.owner.frameGeometry().topLeft()
            event.accept()

    def mouseMoveEvent(self, event: Any) -> None:  # noqa: N802
        if self._drag_start is not None and event.buttons() & Qt.MouseButton.LeftButton:
            self.owner.move(event.globalPosition().toPoint() - self._drag_start)
            event.accept()

    def mouseReleaseEvent(self, event: Any) -> None:  # noqa: N802
        self._drag_start = None
        event.accept()


class NoteWindow(QMainWindow):
    """一个笔记一个独立 OS 窗口：无边框、可拖动、右下角缩放（M11：不透明、无阴影）。"""

    closed = Signal(str)

    def __init__(self, note: dict[str, Any], x: int = 120, y: int = 120, *, focus_chat: bool = False) -> None:
        """
        参数：
            note: 笔记 meta（来自 GET /api/notes）。
            x/y: 窗口左上角屏幕坐标。
            focus_chat: 页面载入后把焦点放进对话输入框（热键秒建笔记时用：开窗即可直接说）。
        """
        super().__init__()
        self.note = note
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
        self.note_id = str(note.get("id") or "")
        self.focus_chat = focus_chat
        self._closing = False
        self._pinned = bool(note.get("pinned"))
        self.created_monotonic = time.monotonic()  # M11 S1 计时：从这里到首帧可见
        flags = Qt.WindowType.FramelessWindowHint
        if self._pinned:
            flags |= Qt.WindowType.WindowStaysOnTopHint
        self.setWindowFlags(flags)
        # M11 S1：绝不使用 WA_TranslucentBackground —— 它会让 QWebEngineView 首帧不提交。
        # P0-D：同名笔记用 id 后 4 位消歧（111 · 5d87），标题栏始终可区分。
        note_title = str(note.get("title") or "笔记")
        note_id = str(note.get("id") or "")
        if note_id:
            note_title = note_title + " · " + note_id[-4:]
        self.setWindowTitle(note_title)
        self.setWindowIcon(QIcon(icon_path()))
        self.resize(NOTE_WINDOW_W, NOTE_WINDOW_H)
        self.move(x, y)

        self._build_editor(note_title)
        self.setMinimumSize(resize_handles.MIN_W, resize_handles.MIN_H)
        self._resize_zones = resize_handles.create_zones(self)
        self._shape_window()
        from native_app.placement import Placement
        self.placement = Placement(self, self.note_id)
        self.view.loadFinished.connect(self._on_page_loaded)
        self.view.setUrl(self._embed_url())

    def _build_editor(self, note_title: str) -> None:
        outer = QFrame()
        outer.setObjectName("noteFrame")
        outer.setStyleSheet(
            "QFrame#noteFrame{background:#f5f4fc;border:1px solid #cbcbe1;border-radius:16px;}"
        )
        self.setCentralWidget(outer)
        layout = QVBoxLayout(outer)
        layout.setContentsMargins(6, 0, 6, 6)
        layout.setSpacing(0)
        self.title_bar = _TitleBar(self, note_title)
        layout.addWidget(self.title_bar)
        self.view = QWebEngineView(outer)
        layout.addWidget(self.view, 1)
        # M11 阶段 0：每个笔记窗口一份 console 日志（label=note-<id>）。
        self.page = LoggedPage("note-" + self.note_id, self)
        self.page.setBackgroundColor(QColor("#ffffff"))
        self.view.setPage(self.page)

    def _shape_window(self) -> None:
        """使用不透明原生裁切，保持 WebEngine 首帧和边缘缩放。"""
        path = QPainterPath()
        path.addRoundedRect(QRectF(self.rect()), 16, 16)
        self.setMask(QRegion(path.toFillPolygon().toPolygon()))
        resize_handles.place_zones(self, self._resize_zones)

    def apply_meta(self, meta: dict[str, Any]) -> None:
        """把磁盘上的 meta 变化应用到窗口：标题 / 置顶标志（阶段 3 窗口内改显隐 → 外壳同步）。"""
        title = str(meta.get("title") or "笔记") + " · " + self.note_id[-4:]
        if title != self.windowTitle():
            self.setWindowTitle(title)
            self.title_bar.label.setText(title)
        pinned = bool(meta.get("pinned"))
        if pinned == self._pinned:
            return
        self._pinned = pinned
        flags = self.windowFlags()
        if pinned:
            flags |= Qt.WindowType.WindowStaysOnTopHint
        else:
            flags &= ~Qt.WindowType.WindowStaysOnTopHint
        visible = self.isVisible()
        self.setWindowFlags(flags)
        if visible:
            self.show()

    def _embed_url(self) -> Any:
        from PySide6.QtCore import QUrl

        return QUrl(APP_BASE + "?embed=note&id=" + self.note_id + "#notes/" + self.note_id + "/chat")

    def _on_page_loaded(self, ok: bool) -> None:
        """页面载入完成：热键建的窗口把键盘焦点放进对话输入框；验证脚本可选注入。"""
        if not ok:
            return
        js_file = os.environ.get("M9_NOTE_JS_AFTER_LOAD")
        if js_file:
            try:
                self.view.page().runJavaScript(Path(js_file).read_text(encoding="utf-8"))
            except OSError:
                pass
        schedule_note_probes(self, self.view, "note-" + self.note_id)
        # M11 S1 兜底：首帧未提交时做一次无感重排（主修是去掉半透明 + 阴影）。
        QTimer.singleShot(0, self._nudge_first_frame)
        if not self.focus_chat:
            return
        self.view.setFocus()
        # 页面里的 hash 已把页签切到"对话"；这里只负责把光标定位到输入框。
        self.view.page().runJavaScript(
            "var input = document.getElementById('chat-input'); if (input) { input.focus(); }"
        )

    def _nudge_first_frame(self) -> None:
        """兜底：resize(w+1,h) → resize(w,h)（0ms 排程），强制 WebEngine 重新提交首帧。"""
        width, height = self.width(), self.height()
        self.resize(width + 1, height)
        QTimer.singleShot(0, lambda: self.resize(width, height))

    def resizeEvent(self, event: Any) -> None:  # noqa: N802
        super().resizeEvent(event)
        if hasattr(self, "_resize_zones"):
            self._shape_window()

    def closeEvent(self, event: Any) -> None:  # noqa: N802
        if not self._closing:
            self._closing = True
            self.closed.emit(self.note_id)
        event.accept()
