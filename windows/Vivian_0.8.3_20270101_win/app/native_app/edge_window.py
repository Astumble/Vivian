"""
edge_window：一条边一个独立的小窗口（M13 阶段 1 + EDA 交互追加）。

所属层：桌面外壳（native_app）。
上游调用者：native_app/connections.py / connector.py（relayout、点击布线、选中改向）。
下游依赖：PySide6；native_app.edge_router 只提供点列。

为什么每条边一个窗口（替代全屏覆盖层）：
    全屏半透明置顶窗口每次移动都要重绘 1440×900 并让 DWM 重新合成；
    改成"每条边只覆盖自己路径的包围盒（+12px padding）"后，一次移动只重绘
    几百×几十像素，且 Windows 的窗口区域（setMask）让线条以外的地方点击穿透。

EDA 交互追加（2026-10-26）：
    · 预览窗是 WindowTransparentForInput：点击布线时它不抢鼠标；
    · 预览线画锚点小圆点；选中线画高亮色 + 两端端点手柄（可拖动改 side）；
    · TargetHighlight 画目标窗口的 1.5px 虚线高亮框（同样不抢鼠标）。
"""

from __future__ import annotations

import math
from typing import Any, Callable

from PySide6.QtCore import QPoint, QRect, Qt
from PySide6.QtGui import QBrush, QColor, QGuiApplication, QPainter, QPainterPath, QPen, QRegion
from PySide6.QtWidgets import QWidget

from native_app import edge_hit, edge_mask, edge_surface

AUTO_COLOR = QColor("#c9a975")      # auto：橙色实线
MANUAL_COLOR = QColor("#848996")    # manual：灰色虚线
PREVIEW_COLOR = QColor("#8199d2")   # 拖拽/点击布线预览：蓝色虚线
HOVER_COLOR = QColor("#9bb9ff")     # 悬停高亮：亮蓝实线
SELECT_COLOR = QColor("#9bb9ff")    # 选中态：亮蓝 3.6px + 端点手柄
TARGET_COLOR = QColor("#9bb9ff")    # 目标窗口虚线框
ANCHOR_COLOR = QColor("#8199d2")    # 已放下的拐角锚点
AUTO_WIDTH = 2.4
MANUAL_WIDTH = 1.8
PREVIEW_WIDTH = 2.0
HOVER_WIDTH = 3.6
SELECT_WIDTH = 3.6
ARROW_SIZE = 9.0
ANCHOR_RADIUS = 4.0
HANDLE_RADIUS = 5.0
PADDING = 12          # 窗口几何 = 路径包围盒 + 12px（需求 1.1）
MASK_TOLERANCE = 2    # 命中区域在描边外再放 2px（需求 1.1）


class EdgeWindow(QWidget):
    """一条边的独立小窗：只画自己的折线/箭头/锚点/手柄，其余区域点击穿透。"""

    def __init__(
        self,
        hover_callback: Callable[[str, bool], None] | None = None,
        click_callback: Callable[[str, str, Any], None] | None = None,
        *,
        interactive: bool = True,
    ) -> None:
        """
        参数：
            hover_callback: enter/leave 回调（controller 统计悬停次数用）。
            click_callback: 选中/端点拖动回调 ("select"|"endpoint_press"|"endpoint_move"|"endpoint_release")。
            interactive: True=产品线窗；False=布线预览窗（WindowTransparentForInput，不抢鼠标）。
        """
        super().__init__(None)
        self._edge: dict[str, Any] = {}
        self._points: list[QPoint] = []
        self._anchors: list[QPoint] = []
        self._preview = False
        self._hover = False
        self._selected = False
        self._endpoint_active = ""
        self._endpoint_origin: tuple[int, int] | None = None
        self._signature: tuple | None = None
        self._interactive = interactive
        self._layered_hit = QGuiApplication.platformName() == "windows"
        self._hover_callback = hover_callback
        self._click_callback = click_callback
        flags = (
            Qt.WindowType.Tool
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowDoesNotAcceptFocus
            | Qt.WindowType.NoDropShadowWindowHint
        )
        self._pinned = False
        if not interactive:
            # 预览窗永远最上；产品线窗按 layer 决定是否置顶（P0-A 三态）。
            flags |= Qt.WindowType.WindowTransparentForInput | Qt.WindowType.WindowStaysOnTopHint
        self.setWindowFlags(flags)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setMouseTracking(True)
        if not interactive:
            self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip("连线：单击选中可改方向；悬停变粗")

    def set_pinned(self, pinned: bool) -> None:
        """layer=pinned 时保持在笔记之上；normal 允许被笔记盖住（改 flags 后必须重贴 mask）。"""
        pinned = bool(pinned)
        if pinned == self._pinned:
            return
        self._pinned = pinned
        was_visible = self.isVisible()
        self.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, pinned)
        if was_visible:
            self.show()
        self._apply_mask()

    def is_pinned(self) -> bool:
        """当前线窗是否置顶（connections 只抬 pinned 的窗口）。"""
        return self._pinned

    # ---------- 数据 ----------
    def update_edge(
        self,
        edge: dict[str, Any],
        points: list[tuple[int, int]],
        *,
        preview: bool = False,
        anchors: list[tuple[int, int]] | None = None,
    ) -> None:
        """
        更新这条边要画的内容与几何。

        参数：
            edge: 边数据（至少含 mode / direction；预览可为空 dict）。
            points: 全局坐标的路径点列（首点=源锚点、末点=目标锚点）。
            preview: True = 布线预览（蓝色虚线 + 锚点圆点）。
            anchors: 已放下的拐角锚点（全局坐标），只用于预览绘制/命中。
        """
        if not points:
            self.hide()
            return
        # P1-2：内容与几何都没变就整段跳过（不 setGeometry/setMask/update，避免高频合成抖动）。
        signature = (str(edge.get("id") or ""), str(edge.get("mode") or "manual"),
                     str(edge.get("direction") or "one"), bool(preview),
                     tuple(points), tuple(anchors or ()))
        if signature == self._signature:
            return
        self._signature = signature
        self._edge = dict(edge or {})
        self._preview = bool(preview)
        current = self.geometry()
        bounds = edge_surface.surface_bounds(points, anchors or [], current, reuse=self._layered_hit, padding=PADDING)
        origin = bounds.topLeft()
        self._points = [QPoint(x, y) - origin for x, y in points]
        self._anchors = [QPoint(x, y) - origin for x, y in (anchors or [])]
        if bounds != current:
            self.setGeometry(bounds)
        if self._interactive:
            self._apply_mask()
        self.update()

    def set_selected(self, selected: bool) -> None:
        """选中态：亮蓝加粗 + 两端画端点手柄；同时扩展 mask 让手柄可点。"""
        if selected == self._selected:
            return
        self._selected = bool(selected)
        self._apply_mask()
        self.update()

    def is_selected(self) -> bool:
        """是否处于选中态（验证用）。"""
        return self._selected

    # ---------- 命中区域 ----------
    def _stroke_pad(self) -> int:
        """
        命中区域相对线中心的半宽。

        固定按"加粗后的线宽"算，而不是悬停时重算：否则鼠标一进入就让 mask 变宽，
        Windows 会重新做区域命中测试，产生 enter→leave 抖动（悬停闪烁）。
        """
        return int(math.ceil(SELECT_WIDTH / 2.0)) + MASK_TOLERANCE

    def _apply_mask(self) -> None:
        """线段矩形 + 箭头 + 锚点圆点 → 窗口区域；未选中时两端挖空，点击穿透到连接点（P0-2）。"""
        if self._layered_hit:
            return  # Windows layered windows hit-test the alpha of the painted surface.
        if len(self._points) < 2:
            self.setMask(QRegion())
            return
        holes = () if self._selected else (self._points[0], self._points[-1])
        # 弯线是 4px 采样（上百个点）：mask 用 12px 稀疏采样，弦高误差 < 0.5px，省 QRegion 并集。
        coarse = self._points[::3] if len(self._points) > 30 else self._points
        if coarse[-1] is not self._points[-1]:
            coarse = coarse + [self._points[-1]]
        both = str(self._edge.get("direction") or "one") == "both" and not self._preview
        reverse_arrow = edge_mask.arrow_polygon(self._points[0], self._points[1]) if both else None
        region = edge_mask.stroke_region(coarse, self._stroke_pad(), reverse_arrow=reverse_arrow, holes=holes)
        for anchor in self._anchors:
            region = region.united(edge_mask.circle_region(anchor, ANCHOR_RADIUS + MASK_TOLERANCE))
        if self._selected:
            region = region.united(edge_mask.circle_region(self._points[0], HANDLE_RADIUS + MASK_TOLERANCE))
            region = region.united(edge_mask.circle_region(self._points[-1], HANDLE_RADIUS + MASK_TOLERANCE))
        self.setMask(region)

    # ---------- 外观 ----------
    def _current_width(self) -> float:
        """当前线宽（选中 > 悬停 > 按 mode/预览）。"""
        if self._selected:
            return SELECT_WIDTH
        if self._hover:
            return HOVER_WIDTH
        if self._preview:
            return PREVIEW_WIDTH
        return AUTO_WIDTH if str(self._edge.get("mode") or "manual") == "auto" else MANUAL_WIDTH

    def _current_color(self) -> QColor:
        """当前颜色（选中/悬停亮蓝；预览蓝；auto 橙；manual 灰）。"""
        if self._selected:
            return QColor(SELECT_COLOR)
        if self._hover:
            return QColor(HOVER_COLOR)
        if self._preview:
            # 预览也按模式区分：auto=橙实线，manual=蓝虚线（P0-1 入口二的即时反馈）
            return QColor(AUTO_COLOR) if str(self._edge.get("mode") or "manual") == "auto" else QColor(PREVIEW_COLOR)
        return QColor(AUTO_COLOR) if str(self._edge.get("mode") or "manual") == "auto" else QColor(MANUAL_COLOR)

    # ---------- 绘制 ----------
    def paintEvent(self, event: Any) -> None:  # noqa: N802 - Qt 命名
        """只画自己窗口内的折线 + 箭头 + 锚点/手柄。"""
        if len(self._points) < 2:
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        color = self._current_color()
        width = self._current_width()
        pen = QPen(color, width)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        manual = str(self._edge.get("mode") or "manual") == "manual"
        if manual and not self._hover and not self._selected:
            pen.setStyle(Qt.PenStyle.DashLine)
            pen.setDashPattern([6.0, 5.0])
        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        path = QPainterPath(self._points[0])
        for point in self._points[1:]:
            path.lineTo(point)
        if self._interactive:
            if self._layered_hit:
                painter.setClipRegion(edge_surface.ink_clip(self.rect(), self._points, self._selected))
            edge_hit.paint_hit_stroke(painter, path, self._stroke_pad())
        painter.drawPath(path)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(color)
        painter.drawPolygon(edge_mask.arrow_polygon(self._points[-1], self._points[-2], ARROW_SIZE))
        if str(self._edge.get("direction") or "one") == "both" and not self._preview:
            painter.drawPolygon(edge_mask.arrow_polygon(self._points[0], self._points[1], ARROW_SIZE))
        # 已放下的拐角锚点（EDA 多点布线）
        for anchor in self._anchors:
            painter.setPen(QPen(QColor(255, 255, 255, 220), 1.2))
            painter.setBrush(QBrush(QColor(ANCHOR_COLOR)))
            painter.drawEllipse(anchor, int(ANCHOR_RADIUS), int(ANCHOR_RADIUS))
        # 选中态：两端端点手柄（可拖拽改方向）
        if self._selected:
            for endpoint in (self._points[0], self._points[-1]):
                painter.setPen(QPen(QColor(255, 255, 255, 240), 1.6))
                painter.setBrush(QBrush(QColor(SELECT_COLOR)))
                painter.drawEllipse(endpoint, int(HANDLE_RADIUS), int(HANDLE_RADIUS))
        painter.end()

    # ---------- 悬停 ----------
    def enterEvent(self, event: Any) -> None:  # noqa: N802
        """鼠标进入线条命中区域：整条线高亮（mask 不变，避免命中区域抖动）。"""
        self._hover = True
        self.update()
        if self._hover_callback is not None:
            self._hover_callback("enter", True)

    def leaveEvent(self, event: Any) -> None:  # noqa: N802
        """鼠标离开：恢复默认线宽/颜色（mask 不变）。"""
        self._hover = False
        self.update()
        if self._hover_callback is not None:
            self._hover_callback("leave", False)

    # ---------- 选中 / 端点拖拽 ----------
    def _near_endpoint(self, point: QPoint) -> str:
        """命中哪个端点手柄（""=没命中）。"""
        if not self._selected or len(self._points) < 2:
            return ""
        limit = HANDLE_RADIUS + 6
        if (point - self._points[0]).manhattanLength() <= limit * 2:
            return "from"
        if (point - self._points[-1]).manhattanLength() <= limit * 2:
            return "to"
        return ""

    def mousePressEvent(self, event: Any) -> None:  # noqa: N802
        """左键：先判端点手柄（拖拽改方向），否则选中这条线。"""
        if not self._interactive or event.button() != Qt.MouseButton.LeftButton:
            return
        if self._click_callback is None:
            return
        which = self._near_endpoint(event.position().toPoint())
        if which:
            self._endpoint_active = which
            self._endpoint_origin = (int(event.globalPosition().x()), int(event.globalPosition().y()))
            self.grabMouse()
            self._click_callback("endpoint_press", self.edge_id(), [which, int(event.globalPosition().x()), int(event.globalPosition().y())])
        else:
            self._click_callback("select", self.edge_id(), None)

    def mouseMoveEvent(self, event: Any) -> None:  # noqa: N802
        """端点拖拽中：把全局坐标回报控制器（由控制器算 side 并 PATCH）。"""
        if self._endpoint_active and self._click_callback is not None:
            self._click_callback("endpoint_move", self.edge_id(), [self._endpoint_active, int(event.globalPosition().x()), int(event.globalPosition().y())])

    def mouseReleaseEvent(self, event: Any) -> None:  # noqa: N802
        """松手：提交端点方向修改。"""
        if not self._endpoint_active:
            return
        which, self._endpoint_active = self._endpoint_active, ""
        origin = self._endpoint_origin or (int(event.globalPosition().x()), int(event.globalPosition().y()))
        self._endpoint_origin = None
        self.releaseMouse()
        if self._click_callback is not None:
            self._click_callback("endpoint_release", self.edge_id(), [
                which, int(event.globalPosition().x()), int(event.globalPosition().y()), origin[0], origin[1],
            ])

    # ---------- 生命周期 ----------
    def close_all(self) -> None:
        """关闭本窗口（保留方法名给需求 1.1 的 close_all 语义）。"""
        self.close()

    @classmethod
    def close_all_windows(cls, windows: Any) -> int:
        """批量关闭线窗；返回关闭数量（控制器删除边时调用）。"""
        count = 0
        for window in list(windows):
            window.close()
            window.deleteLater()
            count += 1
        return count

    def edge_id(self) -> str:
        """这条线对应的边 id（预览为空串）。"""
        return str(self._edge.get("id") or "")

    def global_points(self) -> list[tuple[int, int]]:
        """当前路径的全局坐标点列（验证/探针用来算"线在哪"）。"""
        origin = self.geometry()
        return [(point.x() + origin.x(), point.y() + origin.y()) for point in self._points]

    def is_hovered(self) -> bool:
        """当前是否处于悬停高亮状态（验证用）。"""
        return self._hover


class TargetHighlight(QWidget):
    """布线时目标笔记窗口的 1.5px 虚线高亮框（不抢鼠标）。"""

    def __init__(self) -> None:
        """创建一个透明、置顶、鼠标穿透的矩形高亮框。"""
        super().__init__(None)
        self.setWindowFlags(
            Qt.WindowType.Tool
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.WindowDoesNotAcceptFocus
            | Qt.WindowType.WindowTransparentForInput
            | Qt.WindowType.NoDropShadowWindowHint
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)

    def set_target(self, rect: QRect | None) -> None:
        """显示/隐藏目标框；rect=None 时隐藏。"""
        if rect is None or rect.isNull():
            self.hide()
            return
        bounds = rect.adjusted(-2, -2, 2, 2)
        if bounds != self.geometry():
            self.setGeometry(bounds)
            self.update()
        if not self.isVisible():
            self.show()
            self.raise_()

    def paintEvent(self, event: Any) -> None:  # noqa: N802
        """画 1.5px 虚线高亮框（颜色常量给截图验收用）。"""
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        pen = QPen(QColor(TARGET_COLOR), 1.5)
        pen.setStyle(Qt.PenStyle.DashLine)
        pen.setDashPattern([5.0, 4.0])
        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRect(self.rect().adjusted(2, 2, -3, -3))
        painter.end()
