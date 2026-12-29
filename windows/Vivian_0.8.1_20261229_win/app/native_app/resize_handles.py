"""
resize_handles：笔记窗口四边/四角缩放热区（M13 P0-3）。

所属层：桌面外壳（native_app）。
上游调用者：windows.NoteWindow（创建 8 个热区，resizeEvent 里重新摆放）。
下游依赖：PySide6 控件；不碰连线/网页。

为什么用子控件而不是原生 WM_NCHITTEST：
    NoteWindow 是 Frameless 窗口，四周本来留了 14px 边缘带（连接点也在这条带子里），
    6px 的边热区与 14px 的角热区都落在这条带子或 32px 标题栏上，普通子控件 raise_() 就能命中；
    改窗口过程会影响无边框窗口的整体行为（拖动/最大化/阴影），风险更高，收益不明显。

最小尺寸 360x260：小于它时笔记正文与连接点会互相压住（M12 的既有约束）。
"""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import QPoint, QRect, QTimer, Qt
from PySide6.QtWidgets import QWidget

MIN_W = 360
MIN_H = 260
EDGE = 6
CORNER = 14
NATIVE_EDGES = {
    "left": Qt.Edge.LeftEdge, "right": Qt.Edge.RightEdge,
    "top": Qt.Edge.TopEdge, "bottom": Qt.Edge.BottomEdge,
}

CURSORS = {
    ("top",): Qt.CursorShape.SizeVerCursor,
    ("bottom",): Qt.CursorShape.SizeVerCursor,
    ("left",): Qt.CursorShape.SizeHorCursor,
    ("right",): Qt.CursorShape.SizeHorCursor,
    ("top", "left"): Qt.CursorShape.SizeFDiagCursor,
    ("bottom", "right"): Qt.CursorShape.SizeFDiagCursor,
    ("top", "right"): Qt.CursorShape.SizeBDiagCursor,
    ("bottom", "left"): Qt.CursorShape.SizeBDiagCursor,
}


def _resized(rect: QRect, edges: tuple[str, ...], delta: QPoint) -> QRect:
    """按拖拽方向算新矩形（宽度/高度不小于 MIN_W/MIN_H）。"""
    left, top, right, bottom = rect.left(), rect.top(), rect.right(), rect.bottom()
    if "left" in edges:
        left = min(left + delta.x(), right - MIN_W + 1)
    if "right" in edges:
        right = max(right + delta.x(), left + MIN_W - 1)
    if "top" in edges:
        top = min(top + delta.y(), bottom - MIN_H + 1)
    if "bottom" in edges:
        bottom = max(bottom + delta.y(), top + MIN_H - 1)
    return QRect(left, top, right - left + 1, bottom - top + 1)


class ResizeZone(QWidget):
    """一个缩放热区：edges = ("left",) 或 ("top", "right") 这样的组合。"""

    def __init__(self, owner: Any, edges: tuple[str, ...]) -> None:
        """创建热区（透明背景，只负责光标与拖拽）。"""
        super().__init__(owner)
        self.owner = owner
        self.edges = edges
        self._origin: QPoint | None = None
        self._start = QRect()
        self._pending = QRect()
        self._frame = QTimer(self)
        self._frame.setTimerType(Qt.TimerType.PreciseTimer)
        self._frame.setSingleShot(True)
        self._frame.setInterval(8)
        self._frame.timeout.connect(self._resize)
        self.setCursor(CURSORS.get(edges, Qt.CursorShape.ArrowCursor))
        self.setStyleSheet("background: transparent;")
        self.setToolTip("拖动这里可以缩放笔记窗口")

    def mousePressEvent(self, event: Any) -> None:  # noqa: N802 - Qt 命名
        """优先由窗口系统处理缩放。"""
        if event.button() != Qt.MouseButton.LeftButton:
            return
        edges = Qt.Edge(0)
        for side in self.edges:
            edges |= NATIVE_EDGES[side]
        window = self.owner.windowHandle()
        if window is not None and window.startSystemResize(edges):
            event.accept()
            return
        self._origin = event.globalPosition().toPoint()
        self._start = self.owner.geometry()
        self.grabMouse()

    def mouseMoveEvent(self, event: Any) -> None:  # noqa: N802
        """拖拽中：按全局位移重算几何（owner.setGeometry 会触发 relayout）。"""
        if self._origin is None:
            return
        delta = event.globalPosition().toPoint() - self._origin
        self._pending = _resized(self._start, self.edges, delta)
        if not self._frame.isActive():
            self._frame.start()

    def _resize(self) -> None:
        if self._pending.isValid() and self._pending != self.owner.geometry():
            self.owner.setGeometry(self._pending)

    def mouseReleaseEvent(self, event: Any) -> None:  # noqa: N802
        """松手：释放鼠标捕获。"""
        if self._origin is None:
            return
        self._pending = _resized(self._start, self.edges, event.globalPosition().toPoint() - self._origin)
        self._frame.stop()
        self._resize()
        self._origin = None
        self.releaseMouse()


def create_zones(owner: Any) -> list[ResizeZone]:
    """给窗口建 8 个热区（4 边 + 4 角）；调用方负责 show/摆放。"""
    zones = [ResizeZone(owner, edges) for edges in CURSORS]
    for zone in zones:
        zone.show()
    return zones


def place_zones(window: Any, zones: list[ResizeZone]) -> None:
    """按当前窗口大小摆放热区并 raise 到最上层（含 WebView 之上）。"""
    width, height = window.width(), window.height()
    rects = {
        ("top",): QRect(EDGE, 0, max(1, width - 2 * EDGE), EDGE),
        ("bottom",): QRect(EDGE, height - EDGE, max(1, width - 2 * EDGE), EDGE),
        ("left",): QRect(0, EDGE, EDGE, max(1, height - 2 * EDGE)),
        ("right",): QRect(width - EDGE, EDGE, EDGE, max(1, height - 2 * EDGE)),
        ("top", "left"): QRect(0, 0, CORNER, CORNER),
        ("top", "right"): QRect(width - CORNER, 0, CORNER, CORNER),
        ("bottom", "left"): QRect(0, height - CORNER, CORNER, CORNER),
        ("bottom", "right"): QRect(width - CORNER, height - CORNER, CORNER, CORNER),
    }
    for zone in zones:
        zone.setGeometry(rects[tuple(zone.edges)])
