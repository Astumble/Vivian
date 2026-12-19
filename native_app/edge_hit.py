"""为 Windows 分层窗口的路径提供连续命中像素。"""

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen


def paint_hit_stroke(painter: QPainter, path: QPainterPath, half_width: int) -> None:
    """Windows 会让零 alpha 像素点穿；用 alpha=1 的连续底线保留虚线外观。"""
    painter.save()
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, False)
    pen = QPen(QColor(0, 0, 0, 1), 2 * half_width)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    painter.strokePath(path, pen)
    painter.restore()
