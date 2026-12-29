"""Update moving anchors promptly and settle precise routes off the GUI thread."""
from PySide6.QtCore import QObject, QTimer, Qt

from native_app import edge_router, edge_routes
from native_app.ui_tasks import UiTasks


class EdgeMotion(QObject):
    def __init__(self, parent, redraw):
        super().__init__(parent)
        self.redraw = redraw
        self.settle = QTimer(self)
        self.settle.setSingleShot(True)
        self.settle.setInterval(100)
        self.settle.timeout.connect(redraw)
        self.frame = QTimer(self)
        self.frame.setTimerType(Qt.TimerType.PreciseTimer)
        self.frame.setSingleShot(True)
        self.frame.setInterval(8)
        self.frame.timeout.connect(redraw)
        self.worker = UiTasks(self, "edge-routing")
        self.current = {}
        self.pending = None
        self.completed = None
        self.revision = 0

    def schedule(self, moving=False):
        if moving:
            self.revision += 1
            self.settle.start()
        if not self.frame.isActive():
            self.frame.start()

    def paths(self, edges, windows):
        rects = {id_: edge_routes.window_rect(window) for id_, window in windows.items() if window.isVisible()}
        requested = {}
        result = []
        live = {}
        for edge in edges:
            src, dst = edge.get("from"), edge.get("to")
            if src not in rects or dst not in rects:
                continue
            key = (rects[src], edge.get("fromSide") or "", rects[dst], edge.get("toSide") or "")
            edge_id = edge["id"]
            requested[edge_id] = (key, src, dst)
            previous = self.current.get(edge_id)
            if previous is not None and previous[0] == key:
                points = previous[1]
            else:
                self.completed = None
                points = edge_router.route(*key)
            live[edge_id] = (key, points)
            result.append({"edge": edge, "points": points})
        self.current = live
        signature = (requested, rects)
        if not self.settle.isActive() and self.pending is None and self.completed != signature:
            self._submit(signature)
        return result

    def _submit(self, signature):
        revision = self.revision
        self.pending = signature
        requested, rects = signature

        def compute():
            routes = {}
            for id_, (key, source, target) in requested.items():
                if revision != self.revision:
                    return None
                obstacles = tuple(rect for note, rect in rects.items() if note not in (source, target))
                routes[id_] = (key, edge_routes.settled_path(*key, obstacles))
            return routes

        def apply(routes):
            self.pending = None
            if revision == self.revision:
                self.completed = signature
                if routes is not None:
                    self.current = routes
            self.schedule()

        self.worker.submit(compute, apply)
