"""布线预览使用圆角路径，命中目标后与正式连线路径一致。"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from native_app import edge_bezier, edge_router, edge_routes, edge_selection
from native_app.edge_router import Point
from native_app.ui_tasks import UiTasks


def snap_key(windows: Mapping[str, Any], source_id: str, side: str, cursor: Point, target: Any) -> tuple:
    source = windows[source_id]
    obstacles = tuple(edge_routes.window_rect(window) for note_id, window in windows.items()
                      if note_id not in (source_id, target.note_id) and window.isVisible())
    return (edge_routes.window_rect(source), side, edge_routes.window_rect(target),
            edge_selection.target_side(target, source, cursor), obstacles)


class SnapPreview:
    """Compute one exact route at a time, keeping only the latest target."""

    def __init__(self, parent, repaint):
        self.worker = UiTasks(parent, "edge-preview")
        self.repaint = repaint
        self.requested = None
        self.pending = False
        self.completed = None
        self.points = None

    def update(self, key):
        self.requested = key
        if key is None or key == self.completed:
            return self.points if key is not None else None
        self._schedule()
        return None

    def _schedule(self):
        key = self.requested
        if self.pending or key is None or key == self.completed:
            return
        self.pending = True

        def apply(points):
            self.pending = False
            if key == self.requested:
                self.completed, self.points = key, points
                self.repaint()
            else:
                self._schedule()

        self.worker.submit(lambda: edge_routes.settled_path(*key), apply)


def route_preview(
    windows: Mapping[str, Any], source_id: str, side: str, anchors: list[Point], cursor: Point, target: Any,
) -> list[Point]:
    """空白处沿临时拐点跟随光标，进入目标后吸附到将要提交的路径。"""
    source = windows[source_id]
    if target is not None:
        return edge_routes.settled_path(*snap_key(windows, source_id, side, cursor, target))

    geometry = source.frameGeometry()
    rect = (geometry.x(), geometry.y(), geometry.width(), geometry.height())
    points = edge_router.route_through(rect, side, anchors, cursor)
    return edge_bezier.rounded_polyline(points, fixed=frozenset(anchors))
