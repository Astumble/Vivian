"""开发工具。用项目已有的 Qt 绘制 VA 标记，供桌面和 Windows 构建读取。"""
from pathlib import Path
from struct import pack

from PySide6.QtCore import QBuffer, QIODevice, Qt
from PySide6.QtGui import QColor, QImage, QPainter, QPainterPath


def frame(size: int) -> bytes:
    """矢量字形不依赖开发机字体，16 像素任务栏使用同一轮廓。"""
    image = QImage(256, 256, QImage.Format.Format_ARGB32)
    image.fill(Qt.GlobalColor.transparent)
    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor("#0969da"))
    painter.drawRoundedRect(6, 6, 244, 244, 52, 52)
    path = QPainterPath()
    for points in (
        [(29, 71), (60, 71), (86, 154), (113, 71), (143, 71), (102, 185), (70, 185)],
        [(114, 185), (157, 71), (188, 71), (230, 185), (200, 185), (193, 163),
         (151, 163), (144, 185)],
        [(159, 140), (185, 140), (172, 101)],
    ):
        path.moveTo(*points[0])
        for point in points[1:]:
            path.lineTo(*point)
        path.closeSubpath()
    painter.fillPath(path, Qt.GlobalColor.white)
    painter.end()
    buffer = QBuffer()
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    scaled = image.scaled(size, size, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
    if not scaled.save(buffer, "PNG"):
        raise RuntimeError("PNG encoding failed")
    return bytes(buffer.data())


def icon() -> bytes:
    """ICO 目录分别记录每档 PNG 的偏移与长度，边长 256 使用 0 表示。"""
    sizes = (16, 24, 32, 48, 64, 128, 256)
    header = pack("<HHH", 0, 1, len(sizes))
    offset = len(header) + 16 * len(sizes)
    payload = bytearray()
    for size in sizes:
        data = frame(size)
        header += pack("<BBBBHHII", size % 256, size % 256, 0, 0, 1, 32, len(data), offset + len(payload))
        payload.extend(data)
    return header + payload


if __name__ == "__main__":
    output = Path(__file__).resolve().parents[1] / "src/vivian_agent/ui/vivian-agent.ico"
    output.write_bytes(icon())
