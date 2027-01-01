"""
connector：笔记窗口四边的连接点 + EDA 式单击布线会话 + 选中快捷键（M13 追加）。

为什么改成"单击 → 移动 → 单击"（EDA click-click）：
    M12 是 mousePress → grabMouse → mouseRelease 的"按住拖"，用户真实使用中连续 6 次
    按下 91ms 就松开（还在源窗口上）或松手点不在任何窗口内，全部静默失败。
    现在单击连接点即进入 ROUTING 态：预览窗 WindowTransparentForInput 不抢鼠标，
    移动鼠标实时跟随；单击空白放拐角锚点，单击目标窗口正文即建边；
    Esc/右键取消，Backspace 撤销上一个锚点。

为什么用 grabMouse 而不是全局鼠标钩子：
    grabMouse 是 Qt/Windows 自带的鼠标捕获，不需要注入输入、不引入第三方库；
    ROUTING 态下所有鼠标事件都回到连接点，再由 controller 用全局坐标做命中测试。
"""

from __future__ import annotations

import json
import logging
import os
import urllib.error
from typing import Any

from PySide6.QtCore import QEvent, QObject, QPointF, QTimer, Qt
from PySide6.QtGui import QColor, QCursor, QPainter, QPen
from PySide6.QtWidgets import QApplication, QWidget

from native_app import edge_selection
from native_app.edge_window import EdgeWindow

LOG = logging.getLogger("vivian_agent.connector")


class ConnectorHandle(QWidget):
    """笔记窗口某一边中点的连接点：单击开始 EDA 布线（不再要求按住）。"""

    SIZE = 16

    def __init__(self, owner: Any, side: str, controller: Any) -> None:
        """
        参数：
            owner: 所属的 NoteWindow（要它的 note_id 与几何）。
            side: "top" / "right" / "bottom" / "left"（与后端 EDGE_SIDES 同名）。
        """
        super().__init__(owner)
        self.controller = controller
        self.owner = owner
        self.side = side
        self._hover = False
        self.setFixedSize(self.SIZE, self.SIZE)
        self.setCursor(Qt.CursorShape.CrossCursor)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        self.setToolTip(
            "单击开始布线：移动鼠标实时跟随\n"
            "单击空白 = 放拐角；单击目标笔记正文 = 建边\n"
            "右键 = 选「连线（手动/自动流转）」；布线中 A = 切换模式\n"
            "Esc/右键 = 取消；Backspace = 撤销上一个拐角；Ctrl+单击 = 仅标记（manual）"
        )
        self.setStyleSheet("background: transparent;")

    # ---------- 外观 ----------
    def paintEvent(self, event: Any) -> None:  # noqa: N802 - Qt 命名
        """画一个小圆点：默认半透明蓝灰，悬停/布线中变亮变大。"""
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        controller = self.controller
        active = self._hover or controller.routing_active()
        color = QColor("#a3b9e8") if active else QColor(120, 132, 148, 150)
        color.setAlpha(235 if active else 120)
        painter.setBrush(color)
        painter.setPen(QPen(QColor(255, 255, 255, 220), 1.5))
        margin = 2 if active else 4
        painter.drawEllipse(margin, margin, self.SIZE - margin * 2, self.SIZE - margin * 2)

    def enterEvent(self, event: Any) -> None:  # noqa: N802
        self._hover = True
        self.update()

    def leaveEvent(self, event: Any) -> None:  # noqa: N802
        self._hover = False
        self.update()

    # ---------- 单击布线 ----------
    def mousePressEvent(self, event: Any) -> None:  # noqa: N802
        """左键单击：进入 ROUTING 或（布线中）提交落点/放拐角；右键：取消或选连线模式。"""
        controller = self.controller
        if event.button() == Qt.MouseButton.RightButton:
            if controller.routing_active():
                controller.cancel_routing("right-click")
            else:
                self.show_connector_menu()
            return
        if event.button() != Qt.MouseButton.LeftButton:
            return
        if controller.routing_active():
            controller.routing_click(QPointF(event.globalPosition()))
            return
        mode = "manual" if (event.modifiers() & Qt.KeyboardModifier.ControlModifier) else "auto"
        self.begin_routing(mode, QPointF(event.globalPosition()))

    def begin_routing(self, mode: str = "auto", origin: QPointF | None = None) -> None:
        """开始 EDA 布线（左键单击 / 右键菜单 / Ctrl 单击都走这里）。"""
        controller = self.controller
        self.setCursor(Qt.CursorShape.CrossCursor)
        self.grabMouse()  # 进入布线态后，鼠标事件即使移到别的窗口也回到这里
        self.update()
        controller.start_routing(self.owner.note_id, self.side, origin or QPointF(QCursor.pos()), mode, self)

    def show_connector_menu(self) -> None:
        """右键：选「连线（手动）」或「连线（自动流转）」（P0-1 入口一）。"""
        from native_app import edge_actions

        edge_actions.popup(edge_actions.build_connector_menu(self, lambda mode: self.begin_routing(mode)))

    def release_grab(self) -> None:
        """布线结束/取消时释放鼠标捕获并恢复光标。"""
        try:
            self.releaseMouse()
        except Exception:  # noqa: BLE001 - 未抓取时 release 不应崩
            pass
        self.unsetCursor()
        self.update()


class RoutingSession(QObject):
    """一次 click-click 布线会话：单击起点 → 移动 → 单击落点/拐角。"""

    def __init__(self, controller: Any, handle: ConnectorHandle, note_id: str, side: str, mode: str) -> None:
        """创建会话（不启动）；start() 才装事件过滤器并开 16ms 跟随定时器。"""
        super().__init__()
        self.controller = controller
        self.handle = handle
        self.note_id = note_id
        self.side = side
        self.mode = mode if mode in ("auto", "manual") else "manual"
        self.anchors: list[tuple[int, int]] = []
        self.active = True
        self._saving = False
        self._last_cursor = None
        self._event_filter_installed = False
        self._timer = QTimer(self)
        self._timer.setTimerType(Qt.TimerType.PreciseTimer)
        self._timer.setInterval(8)
        self._timer.timeout.connect(self._tick)

    def start(self) -> None:
        """启动：装 Esc/Backspace/失活事件过滤器，开 16ms 跟随定时器，立即画一帧。"""
        application = QApplication.instance()
        if application is not None:
            application.installEventFilter(self)
            self._event_filter_installed = True
        self._timer.start()
        self._tick()
        LOG.info("route-ui-start note=%s side=%s mode=%s", self.note_id, self.side, self.mode)

    def _tick(self) -> None:
        if self.active and not self._saving:
            point = QCursor.pos()
            cursor = (point.x(), point.y())
            if cursor != self._last_cursor:
                self._last_cursor = cursor
                self.controller.update_routing(self.note_id, self.side, self.anchors, cursor)

    def refresh_preview(self) -> None:
        self._last_cursor = None
        self._tick()

    def _saved(self, ok: bool) -> None:
        if not self.active:
            return
        self._saving = False
        if ok:
            self._stop()
        else:
            self.handle.setCursor(Qt.CursorShape.CrossCursor)
            self._last_cursor = None

    def click(self, pos: QPointF) -> None:
        """单击：命中目标笔记=建边；否则放一个拐角锚点，继续布线。"""
        if not self.active or self._saving:
            return
        x, y = int(pos.x()), int(pos.y())
        target = self.controller.note_at((x, y), exclude=self.note_id)
        if target is not None:
            source = self.controller._windows.get(self.note_id)
            to_side = edge_selection.target_side(target, source, (x, y)) if source is not None else self.controller.side_near(target, (x, y))
            self._saving = True
            self.handle.setCursor(Qt.CursorShape.BusyCursor)
            self.controller.commit_routing(self.note_id, self.side, target.note_id, to_side, self.mode, self._saved)
            return
        self.anchors.append((x, y))
        self._last_cursor = None
        self._tick()

    def toggle_mode(self) -> str:
        """布线中按 A：手动/自动互切（预览线颜色/线型立即反映，P0-1 入口二）。"""
        if self._saving:
            return self.mode
        self.mode = "auto" if self.mode == "manual" else "manual"
        point = QCursor.pos()
        self.controller.update_routing(self.note_id, self.side, self.anchors, (point.x(), point.y()))
        LOG.info("route-mode mode=%s", self.mode)
        return self.mode

    def undo(self) -> None:
        """Backspace：撤销上一个拐角锚点，预览回退到前一段。"""
        if not self.active:
            return
        if self._saving:
            return
        if self.anchors:
            self._last_cursor = None
            removed = self.anchors.pop()
            LOG.info("route-anchor-undo point=%r count=%d", removed, len(self.anchors))
        self._tick()

    def cancel(self, reason: str = "esc") -> None:
        if not self.active or (self._saving and reason in ("esc", "right-click")):
            return
        self._stop()
        LOG.info("route-cancel reason=%s", reason)

    def _stop(self) -> None:
        """清理：停定时器、移除事件过滤器、释放鼠标捕获、隐藏预览。"""
        self.active = False
        self._timer.stop()
        application = QApplication.instance()
        if application is not None and self._event_filter_installed:
            application.removeEventFilter(self)
            self._event_filter_installed = False
        self.handle.release_grab()
        self.controller.end_routing(self)
        LOG.info("route-ui-stop note=%s", self.note_id)

    def eventFilter(self, obj: QObject, event: QEvent) -> bool:  # noqa: N802
        """布线中的键盘/失活处理：Esc 取消、Backspace 撤销、应用失活取消。"""
        if not self.active:
            return False
        if event.type() == QEvent.Type.KeyPress:
            if event.key() == Qt.Key.Key_Escape:
                self.cancel("esc")
                return True
            if event.key() == Qt.Key.Key_Backspace:
                self.undo()
                return True
            if event.key() == Qt.Key.Key_A:
                self.toggle_mode()
                return True
        elif event.type() == QEvent.Type.ApplicationDeactivate:
            self.cancel("app-deactivate")
        return False


class SelectionKeys(QObject):
    """选中线的快捷键/点击空白取消：1-4 改 fromSide、Delete 删除、Esc 取消选中。"""

    SIDE_KEYS = {
        Qt.Key.Key_1: "top",
        Qt.Key.Key_2: "right",
        Qt.Key.Key_3: "bottom",
        Qt.Key.Key_4: "left",
    }

    def __init__(self, controller: Any) -> None:
        """保存控制器引用；install() 时挂到 QApplication。"""
        super().__init__()
        self.controller = controller
        self._installed = False

    def set_enabled(self, enabled: bool) -> None:
        """只在有选中线时拦截应用事件。"""
        if self._installed == enabled:
            return
        application = QApplication.instance()
        if application is not None:
            (application.installEventFilter if enabled else application.removeEventFilter)(self)
            self._installed = enabled

    def eventFilter(self, obj: QObject, event: QEvent) -> bool:  # noqa: N802
        """处理选中态按键；点击非线窗区域则取消选中。"""
        controller = self.controller
        if event.type() == QEvent.Type.KeyPress and controller.selected_edge_id():
            key = event.key()
            if key in self.SIDE_KEYS:
                self.patch_side(controller.selected_edge_id(), self.SIDE_KEYS[key])
                return True
            if key in (Qt.Key.Key_H, Qt.Key.Key_P, Qt.Key.Key_N):
                from native_app import edge_actions
                edge_actions.apply_layer_key(controller, key)
                return True
            if key == Qt.Key.Key_Delete:
                self.delete_selected()
                return True
            if key == Qt.Key.Key_Escape:
                controller.deselect_edge()
                return True
        elif event.type() == QEvent.Type.MouseButtonPress and controller.selected_edge_id() and not controller.routing_active():
            if hasattr(event, "globalPosition"):
                widget = QApplication.widgetAt(event.globalPosition().toPoint())
                if isinstance(widget, EdgeWindow):
                    if event.button() == Qt.MouseButton.RightButton:
                        self.show_edge_menu(controller.selected_edge_id())
                        return True
                else:
                    controller.deselect_edge()
        return False

    def show_edge_menu(self, edge_id: str) -> None:
        """选中线右键：设为自动流转 / 设为手动 / 删除（P0-1 入口三）。"""
        from native_app import edge_actions

        edge = self.controller.edge_by_id(edge_id) or {}
        menu = edge_actions.build_edge_menu(
            None, edge,
            lambda mode: edge_actions.set_edge_mode(self.controller, edge_id, mode),
            self.delete_selected,
            lambda layer: edge_actions.set_edge_layer(self.controller, edge_id, layer),
        )
        edge_actions.popup(menu)

    # ---------- 改方向 / 删除（放这里以免 connections.py 超过 400 行） ----------
    def patch_side(self, edge_id: str, side: str) -> bool:
        """PATCH 一条边的 fromSide（键盘 1/2/3/4 改向）；日志写 before/after。"""
        if side not in edge_selection.SIDES:
            return False
        before = str((self.controller.edge_by_id(edge_id) or {}).get("fromSide") or "")
        try:
            result = self.controller.http("PATCH", "/api/edges/" + edge_id, {"fromSide": side})
        except (urllib.error.URLError, OSError, ValueError) as error:
            LOG.warning("edge-patch-failed %s", error)
            return False
        LOG.info("edge-select-side id=%s fromSide %s->%s body=%s response=%s", edge_id, before, side,
                 json.dumps({"fromSide": side}), json.dumps(result, ensure_ascii=False))
        if not isinstance(result, dict) or not result.get("ok"):
            return False
        self.controller.refresh()
        return True

    def patch_endpoint(self, edge_id: str, which: str, payload: list) -> bool:
        """
        端点拖拽松手：吸附连接点/最近边/第二近边判定后 PATCH fromSide/toSide。

        payload 来自 EdgeWindow.mouseReleaseEvent：[which, x, y, press_x, press_y]。
        只改这一端的 side，不改 from/to 指向的笔记（拖动的是锚点不是连接关系）。
        """
        edge = self.controller.edge_by_id(edge_id)
        if edge is None:
            return False
        window = self.controller._windows.get(str(edge.get(which) or ""))
        if window is None:
            return False
        point = (int(payload[1]), int(payload[2])) if len(payload) >= 3 else (0, 0)
        origin = (int(payload[3]), int(payload[4])) if len(payload) >= 5 else point
        field = "fromSide" if which == "from" else "toSide"
        before = str(edge.get(field) or "")
        rect = window.frameGeometry()
        dragged = edge_selection.drag_distance(origin, point)
        decision = edge_selection.pick_side(
            (rect.x(), rect.y(), rect.width(), rect.height()), point, before, dragged,
            edge_selection.handle_sides(window),
        )
        body = {field: decision["side"]}
        LOG.info("edge-endpoint-pick id=%s %s before=%s after=%s reason=%s drag=%.1f nearest=%s second=%s snap=%s",
                 edge_id, field, before, decision["side"], decision["reason"], dragged,
                 decision["nearest"], decision["second"], json.dumps(decision["snap"], ensure_ascii=False))
        try:
            result = self.controller.http("PATCH", "/api/edges/" + edge_id, body)
        except (urllib.error.URLError, OSError, ValueError) as error:
            LOG.warning("edge-endpoint-failed %s", error)
            return False
        LOG.info("edge-endpoint-update id=%s body=%s point=%r response=%s", edge_id,
                 json.dumps(body), point, json.dumps(result, ensure_ascii=False))
        if not isinstance(result, dict) or not result.get("ok"):
            return False
        self.controller.refresh()
        return True

    def delete_selected(self) -> bool:
        """Delete：二次确认后 DELETE /api/edges/<id>（测试可用 M13_AUTO_CONFIRM=1 跳过弹窗）。"""
        edge_id = self.controller.selected_edge_id()
        if not edge_id:
            return False
        if os.environ.get("M13_AUTO_CONFIRM") != "1":
            from PySide6.QtWidgets import QMessageBox

            answer = QMessageBox.question(None, "删除连线", "删除这条连线？\n" + edge_id)
            if answer != QMessageBox.StandardButton.Yes:
                LOG.info("edge-delete-cancelled id=%s", edge_id)
                return False
        try:
            result = self.controller.http("DELETE", "/api/edges/" + edge_id)
        except (urllib.error.URLError, OSError, ValueError) as error:
            LOG.warning("edge-delete-failed %s", error)
            return False
        LOG.info("edge-delete id=%s response=%s", edge_id, json.dumps(result, ensure_ascii=False))
        self.controller.deselect_edge()
        self.controller.refresh()
        return True
