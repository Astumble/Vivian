"""
connections：桌面笔记连线的控制器（M13 阶段 1 + EDA 交互追加）。

所属层：桌面外壳（native_app）。
上游调用者：connector.py（连接点/布线会话）、windows.py（窗口登记/移动通知）。
下游依赖：edge_window.py（每条边一个小窗 + 预览 + 目标高亮）、edge_routes.py（路径）、
          后端 /api/edges、/api/ui/edge-visibility。

架构：每条边一个可点击穿透的小窗。移动或缩放时立即跟随端点，停稳后在后台计算避障。
EDA：单击连接点进入 ROUTING（connector.RoutingSession）：预览跟随、空白放拐角、
单击目标建边、Esc/右键取消、Backspace 撤销；单击线选中，1-4 改 fromSide，Delete 删除。
"""

from __future__ import annotations

import json
import logging
import os
import time
import urllib.error
import urllib.request
from native_app.session import local_request
from typing import Any

from PySide6.QtCore import QObject, QPointF, QTimer

from native_app import edge_actions, edge_layers, edge_preview, edge_routes
from native_app.edge_motion import EdgeMotion
from native_app.ui_tasks import UiTasks
from native_app.edge_window import EdgeWindow, TargetHighlight

LOG = logging.getLogger("vivian_agent.connections")
from vivian_agent.config import SERVICE_URL as BASE
REFRESH_MS = 2000
HTTP_TIMEOUT_S = 4.0
SIDES = ("top", "right", "bottom", "left")


def _http(method: str, path: str, payload: dict[str, Any] | None = None) -> Any:
    """最小 HTTP 客户端（标准库；本地服务）。"""
    body = None
    headers = {"Accept": "application/json"}
    if payload is not None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        headers["Content-Type"] = "application/json"
    request = urllib.request.Request(BASE + path, data=body, headers=headers, method=method)
    with urllib.request.urlopen(local_request(request), timeout=HTTP_TIMEOUT_S) as response:
        raw = response.read().decode("utf-8")
    return json.loads(raw) if raw.strip() else {}


class ConnectionController(QObject):
    """全局单例：笔记窗口、边窗口、布线会话、选中态与可见性。"""

    def __init__(self) -> None:
        """创建空控制器；定时器在第一次登记窗口时启动（此时 QApplication 已存在）。"""
        super().__init__()
        self._windows: dict[str, Any] = {}
        self._edge_windows: dict[str, EdgeWindow] = {}
        self._preview: EdgeWindow | None = None
        self._highlight: TargetHighlight | None = None
        self._route_session: Any = None
        self._selected_id = ""
        self._endpoint: dict[str, Any] | None = None
        self._edges: list[dict[str, Any]] = []
        self._started = False
        self._visible = True
        self._hover_counts = {"enter": 0, "leave": 0}
        self._raise_order: list[str] = []
        self._raise_pending = True
        self._last_relayout_ms = 0.0
        self._refresh_timer = QTimer(self)
        self._refresh_timer.setInterval(REFRESH_MS)
        self._refresh_timer.timeout.connect(self.refresh)
        self._motion = EdgeMotion(self, self._relayout)
        self._snap = edge_preview.SnapPreview(self, self._refresh_preview)
        self._io = UiTasks(self, "edge-service")
        self._polling = False
        self._selection_keys: Any = None

    def _ensure_started(self) -> None:
        """第一次登记窗口时启动 2s 轮询并安装选中快捷键。"""
        if self._started:
            return
        self._started = True
        self._refresh_timer.start()
        from native_app.connector import SelectionKeys

        self._selection_keys = SelectionKeys(self)
        QTimer.singleShot(600, self.refresh)

    def register(self, note_id: str, window: Any) -> None:
        """笔记窗口打开时登记；立刻排一次 relayout。"""
        self._windows[note_id] = window
        self._ensure_started()
        LOG.info("note-registered %s windows=%d", note_id, len(self._windows))
        self._raise_pending = True
        self.schedule_relayout()

    def unregister(self, note_id: str) -> None:
        """笔记窗口关闭：注销并排一次 relayout（它的边随之隐藏/销毁）。"""
        if self._route_session and self._route_session.note_id == note_id:
            self.cancel_routing("source-close")
        self._windows.pop(note_id, None)
        LOG.info("note-unregistered %s windows=%d", note_id, len(self._windows))
        self._raise_pending = True
        self.schedule_relayout()

    def schedule_relayout(self, moving=False) -> None:
        self._ensure_started()
        self._motion.schedule(moving)

    def raise_edges(self) -> None:
        """请求把线窗重新抬到最上（笔记被激活/显示时）。"""
        self._raise_pending = True
        self.schedule_relayout()

    def refresh(self) -> None:
        """取最新边和可见性，避免轮询阻塞拖动。"""
        if self._polling or not self._windows:
            return
        self._polling = True

        def read():
            return _http("GET", "/api/edges"), _http("GET", "/api/ui/edge-visibility")

        def apply(snapshot):
            self._polling = False
            if snapshot is None:
                return
            data, visibility = snapshot
            self._edges = edge_layers.visible_edges(data.get("edges", []) if isinstance(data, dict) else data)
            self._apply_visibility(bool(visibility.get("visible", self._visible)))
            self.schedule_relayout()

        self._io.submit(read, apply)

    def _apply_visibility(self, visible: bool) -> None:
        """可见性变化时 show/hide 全部线窗（预览不受影响）。"""
        visible = bool(visible)
        if visible == self._visible:
            return
        self._visible = visible
        LOG.info("edge-visibility visible=%s", visible)
        if not visible:
            for window in self._edge_windows.values():
                window.hide()
            self.cancel_routing("edges-hidden")  # 隐藏连线=结束布线，否则 16ms 跟随定时器会把预览重新 show 出来
            edge_actions.hide_transient(self)  # 隐藏连线时别留下预览/目标虚线框
        else:
            self._raise_pending = True
            self.schedule_relayout()

    def _sync_edge_windows(self, paths: list[dict[str, Any]]) -> None:
        """对齐线窗集合：新增建窗、消失销毁、已有更新；选中态同步。"""
        wanted: set[str] = set()
        for path in paths:
            edge = path["edge"]
            edge_id = str(edge.get("id") or "")
            if not edge_id:
                continue
            wanted.add(edge_id)
            window = self._edge_windows.get(edge_id)
            if window is None:
                window = EdgeWindow(self._on_hover, self._on_edge_event)
                self._edge_windows[edge_id] = window
                LOG.info("edge-window-created %s", edge_id)
                self._raise_pending = True
            window.update_edge(edge, path["points"])
            edge_layers.apply_layer(window, edge)
            window.set_selected(edge_id == self._selected_id)
            if self._visible and not window.isVisible():
                window.show()
            elif not self._visible and window.isVisible():
                window.hide()
        for edge_id in list(self._edge_windows):
            if edge_id in wanted:
                continue
            window = self._edge_windows.pop(edge_id)
            LOG.info("edge-window-destroyed %s", edge_id)
            window.close()
            window.deleteLater()
        if self._selected_id and self._selected_id not in self._edge_windows:
            self.deselect_edge()

    def _relayout(self) -> None:
        """重算路径 → 更新线窗 → 只抬 pinned 线窗（normal 允许被笔记盖住）。"""
        started = time.monotonic()
        if not self._visible:
            return
        paths = self._motion.paths(self._edges, self._windows)
        self._sync_edge_windows(paths)
        if not self.routing_active():
            edge_actions.hide_transient(self)  # 没在布线就别留着预览/虚线框（P2-1）
        if self._preview is not None and self._preview.isVisible():
            self._preview.raise_()
        if self._visible and self._raise_pending:
            self._raise_all()
            self._raise_pending = False
        self._last_relayout_ms = (time.monotonic() - started) * 1000.0
        LOG.debug("relayout paths=%d windows=%d ms=%.2f", len(paths), len(self._edge_windows), self._last_relayout_ms)

    def _raise_all(self) -> None:
        """按固定顺序 raise 线窗（预览最后），顺序变化时写日志供验收。"""
        order = [edge_id for edge_id, window in self._edge_windows.items() if window.is_pinned()]
        for edge_id in order:
            self._edge_windows[edge_id].raise_()
        if self._preview is not None and self._preview.isVisible():
            self._preview.raise_()
        if order != self._raise_order:
            self._raise_order = order
            LOG.info("raise-order %s", order)

    def routing_active(self) -> bool:
        """是否处于 ROUTING 态。"""
        return self._route_session is not None and bool(getattr(self._route_session, "active", False))

    def start_routing(self, note_id: str, side: str, global_pos: QPointF, mode: str, handle: Any) -> None:
        """连接点单击：创建布线会话（预览窗 input-transparent，不抢鼠标）。"""
        if self._route_session is not None:
            self.cancel_routing("restart")
        self._ensure_route_windows()
        from native_app.connector import RoutingSession

        side = side if side in SIDES else "right"
        self._route_session = RoutingSession(self, handle, note_id, side, mode)
        self._route_session.start()
        LOG.info("route-start note=%s side=%s mode=%s", note_id, side, mode)

    def routing_click(self, pos: QPointF) -> None:
        """单击：交给会话判断"落点/拐角"。"""
        if self._route_session is not None:
            self._route_session.click(pos)

    def cancel_routing(self, reason: str = "esc") -> None:
        """取消布线：隐藏预览/高亮、释放鼠标捕获、无数据写入。"""
        if self._route_session is not None:
            self._route_session.cancel(reason)

    def end_routing(self, session: Any) -> None:
        """布线会话结束（完成/取消）后 controller 侧清理。"""
        if session is self._route_session:
            self._route_session = None
        self._snap.update(None)
        if self._preview is not None:
            self._preview.hide()
        if self._highlight is not None:
            self._highlight.set_target(None)
        LOG.info("route-end selected=%s windows=%d", self._selected_id, len(self._edge_windows))

    def _ensure_route_windows(self) -> None:
        """懒创建预览窗（非交互）与目标高亮窗。"""
        if self._preview is None:
            self._preview = EdgeWindow(self._on_hover, interactive=False)
        if self._highlight is None:
            self._highlight = TargetHighlight()

    def _refresh_preview(self) -> None:
        if self._route_session is not None:
            self._route_session.refresh_preview()

    def update_routing(self, note_id: str, side: str, anchors: list[tuple[int, int]], cursor: tuple[int, int]) -> None:
        """重算预览路径、显示目标虚线高亮（命中目标窗口时）。"""
        if self._route_session is None or self._preview is None:
            return
        if note_id not in self._windows:
            return
        target = self.note_at(cursor, exclude=note_id)
        key = edge_preview.snap_key(self._windows, note_id, side, cursor, target) if target else None
        snapped = self._snap.update(key)
        points = snapped or edge_preview.route_preview(self._windows, note_id, side, anchors, cursor, None)
        mode = str(getattr(self._route_session, "mode", "manual"))
        self._preview.update_edge({"id": "", "mode": mode, "direction": "one"}, points,
                                  preview=True, anchors=None if snapped else anchors)
        if not self._preview.isVisible():
            self._preview.show()
            self._preview.raise_()
        if self._highlight is not None:
            self._highlight.set_target(target.frameGeometry() if target is not None else None)

    def commit_routing(self, source, from_side, target, to_side, mode, finished) -> None:
        payload = {"from": source, "to": target, "mode": mode, "direction": "one",
                   "fromSide": from_side, "toSide": to_side}
        bounds = {id_: edge_routes.window_rect(window) for id_, window in self._windows.items() if window.isVisible()}
        if source not in bounds or target not in bounds:
            finished(False)
            return
        key = (bounds[source], from_side, bounds[target], to_side)
        obstacles = tuple(rect for id_, rect in bounds.items() if id_ not in (source, target))

        def save():
            result = _http("POST", "/api/edges", payload)
            return result, edge_routes.settled_path(*key, obstacles) if result.get("ok") else []

        def apply(response):
            result, points = response or ({}, [])
            edge = result.get("edge")
            if edge:
                self._motion.current[edge["id"]] = (key, points)
                self._edges = edge_layers.visible_edges(
                    [row for row in self._edges if row["id"] != edge["id"]] + [edge])
                self.schedule_relayout()
            finished(bool(edge))
            if not edge:
                error = result.get("error") or "连线服务暂时不可用"
                edge_actions.warn(None, "创建连线失败", edge_actions.create_failed_message(error))

        self._io.submit(save, apply)

    # ---------- 命中测试 ----------
    def note_at(self, point: tuple[int, int], exclude: str = "") -> Any:
        """全局坐标命中哪个笔记窗口（只按 frameGeometry，不依赖 WebEngine 子窗口）。"""
        from PySide6.QtCore import QPoint

        target = QPoint(int(point[0]), int(point[1]))
        for note_id, window in self._windows.items():
            if note_id == exclude or not window.isVisible():
                continue
            if window.frameGeometry().contains(target):
                return window
        return None

    def side_near(self, window: Any, point: tuple[int, int]) -> str:
        """光标离窗口哪条边最近（作为 toSide / 端点新 side）。"""
        rect = window.frameGeometry()
        x, y = int(point[0]), int(point[1])
        distances = {"top": abs(y - rect.top()), "bottom": abs(y - rect.bottom()), "left": abs(x - rect.left()), "right": abs(x - rect.right())}
        return min(distances, key=distances.get)

    def selected_edge_id(self) -> str:
        """当前选中的边 id（""=未选中）。"""
        return self._selected_id

    def select_edge(self, edge_id: str) -> None:
        """选中一条线：亮蓝加粗 + 两端手柄。"""
        if edge_id == self._selected_id:
            return
        self.deselect_edge()
        self._selected_id = edge_id
        self._selection_keys.set_enabled(True)
        window = self._edge_windows.get(edge_id)
        if window is not None:
            window.set_selected(True)
            window.raise_()
        LOG.info("edge-select id=%s", edge_id)

    def deselect_edge(self) -> None:
        """取消选中。"""
        if not self._selected_id:
            return
        window = self._edge_windows.get(self._selected_id)
        if window is not None:
            window.set_selected(False)
        LOG.info("edge-deselect id=%s", self._selected_id)
        self._selected_id = ""
        self._selection_keys.set_enabled(False)

    def http(self, method: str, path: str, payload: dict[str, Any] | None = None) -> Any:
        """给 connector.SelectionKeys 用的 HTTP 门面（避免循环 import）。"""
        return _http(method, path, payload)

    def edge_by_id(self, edge_id: str) -> dict[str, Any] | None:
        """按 id 取当前边数据（端点拖拽算 side 用）。"""
        return next((row for row in self._edges if row.get("id") == edge_id), None)

    def _on_edge_event(self, action: str, edge_id: str, payload: Any) -> None:
        """EdgeWindow 的鼠标回调：选中 / 端点拖拽。"""
        if action == "select":
            self.select_edge(edge_id)
        elif action == "endpoint_press":
            self._endpoint = {"edge_id": edge_id, "which": str((payload or ["from"])[0])}
            LOG.info("edge-endpoint-start id=%s which=%s", edge_id, self._endpoint["which"])
        elif action == "endpoint_release":
            if self._endpoint is not None and self._endpoint.get("edge_id") == edge_id and self._selection_keys is not None:
                self._selection_keys.patch_endpoint(edge_id, str(self._endpoint.get("which", "from")), list(payload or []))
            self._endpoint = None

    # ---------- 悬停统计 ----------
    def _on_hover(self, kind: str, entering: bool) -> None:
        """enter/leave 计数 + 日志。"""
        if kind in self._hover_counts:
            self._hover_counts[kind] += 1
        LOG.info("edge-hover kind=%s entering=%s counts=%s", kind, entering, dict(self._hover_counts))

    def edge_window_count(self) -> int:
        """当前进程内边线窗数量（验收 #8/#10）。"""
        return len(self._edge_windows)

    def stats(self) -> dict[str, Any]:
        """当前状态快照（探针/报告用）。"""
        return {"edge_windows": len(self._edge_windows), "edges": len(self._edges), "visible": self._visible,
                "selected": self._selected_id, "routing": self.routing_active(),
                "preview_visible": bool(self._preview is not None and self._preview.isVisible()),
                "last_relayout_ms": round(self._last_relayout_ms, 3), "raise_order": list(self._raise_order),
                "hover_counts": dict(self._hover_counts)}


controller = ConnectionController()
