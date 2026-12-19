"""
edge_mask：线窗命中区域（mask）的几何计算（M13 P0-2 / P1-1）。

所属层：桌面外壳（native_app）。
上游调用者：edge_window.EdgeWindow（每次 update_edge / set_selected）。
下游依赖：PySide6 的 QRegion / QPolygon / QRect（不碰窗口生命周期）。

为什么单独成文件：
    edge_window.py 已接近 400 行（硬约束），而 mask 规则（线段矩形 + 箭头 + 端点可点穿）
    需要同时被 P1-1 的贝塞尔采样点复用；抽出来后两边只共享一套"哪里有墨/哪里可点"。

端点孔（P0-2）：
    线窗是置顶窗口，mask 覆盖整条线时会把笔记的连接点吃掉，看起来"同一个点只能连一次"。
    未选中时把两端 10px 圆从 mask 里挖掉，点击直接落到下面的连接点，于是同一个点能连续起线；
    选中时保留端点手柄（要能拖端点改方向）。
"""

from __future__ import annotations

import math

from PySide6.QtCore import QPoint, QRect
from PySide6.QtGui import QPolygon, QRegion

ENDPOINT_HOLE = 10


def arrow_polygon(tip: QPoint, before: QPoint, size: float = 9.0) -> QPolygon:
    """在 tip 处构造实心三角箭头（方向 = before → tip）。"""
    dx = tip.x() - before.x()
    dy = tip.y() - before.y()
    length = math.hypot(dx, dy) or 1.0
    ux, uy = dx / length, dy / length
    px, py = -uy, ux
    base = QPoint(int(round(tip.x() - ux * size)), int(round(tip.y() - uy * size)))
    left = QPoint(int(round(base.x() + px * size * 0.55)), int(round(base.y() + py * size * 0.55)))
    right = QPoint(int(round(base.x() - px * size * 0.55)), int(round(base.y() - py * size * 0.55)))
    return QPolygon([tip, left, right])


def segment_region(a: QPoint, b: QPoint, pad: int) -> QRegion:
    """一条线段的命中矩形（水平/垂直/斜线统一用外接矩形兜底）。"""
    left = min(a.x(), b.x()) - pad
    top = min(a.y(), b.y()) - pad
    width = abs(b.x() - a.x()) + pad * 2 + 1
    height = abs(b.y() - a.y()) + pad * 2 + 1
    return QRegion(QRect(left, top, max(1, width), max(1, height)))


def circle_region(center: QPoint, radius: float) -> QRegion:
    """圆点的命中区域（端点手柄/锚点要能点到）。"""
    size = int(radius * 2 + 2)
    return QRegion(QRect(center.x() - size // 2, center.y() - size // 2, size, size), QRegion.RegionType.Ellipse)


def stroke_region(
    points: list[QPoint], pad: int, *, arrow: bool = True, reverse_arrow: QPolygon | None = None,
    holes: tuple[QPoint, ...] = (),
) -> QRegion:
    """
    折线的命中区域：每段矩形 + 末端箭头，再按 holes 挖掉圆形（端点让点击穿透）。

    参数：
        points: 窗口局部坐标的点列（>=2）。
        pad: 命中半宽。
        arrow: 是否包含末端箭头区域。
        reverse_arrow: 双向线的起点箭头区域。
        holes: 需要挖成"点击穿透"的圆心（未选中时是两端锚点）。
    """
    if len(points) < 2:
        return QRegion()
    region = QRegion()
    for index in range(1, len(points)):
        region = region.united(segment_region(points[index - 1], points[index], pad))
    if arrow:
        region = region.united(QRegion(arrow_polygon(points[-1], points[-2])))
    if reverse_arrow is not None:
        region = region.united(QRegion(reverse_arrow))
    for hole in holes:
        region = region.subtracted(circle_region(hole, ENDPOINT_HOLE))
    return region
