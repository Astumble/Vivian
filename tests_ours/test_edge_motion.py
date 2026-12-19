from PySide6.QtCore import QRect
from PySide6.QtWidgets import QApplication

from native_app.edge_motion import EdgeMotion
from native_app.edge_router import side_mid


class Window:
    def __init__(self, x, y):
        self.bounds = QRect(x, y, 200, 140)

    def frameGeometry(self):
        return self.bounds

    def isVisible(self):
        return True


def test_repeated_changes_keep_the_queued_frame():
    app = QApplication.instance() or QApplication([])
    layout = EdgeMotion(None, lambda: None)
    layout.schedule(moving=True)
    timer_id = layout.frame.timerId()
    for _ in range(45):
        layout.schedule(moving=True)
        assert layout.frame.timerId() == timer_id
    layout.frame.stop()
    layout.settle.stop()
    layout.deleteLater()
    app.processEvents()


def test_drag_moves_only_edges_with_changed_anchors():
    app = QApplication.instance() or QApplication([])
    layout = EdgeMotion(None, lambda: None)
    windows = {"a": Window(0, 0), "b": Window(250, 0), "c": Window(0, 280), "d": Window(250, 280)}
    edges = [
        {"id": "ab", "from": "a", "to": "b", "fromSide": "right", "toSide": "left"},
        {"id": "cd", "from": "c", "to": "d", "fromSide": "right", "toSide": "left"},
    ]
    layout.schedule(moving=True)
    initial = layout.paths(edges, windows)
    windows["a"].bounds.translate(7, 19)
    layout.schedule(moving=True)
    moved = layout.paths(edges, windows)
    assert moved[0]["points"][0] == side_mid((7, 19, 200, 140), "right")
    assert moved[0]["points"] != initial[0]["points"]
    assert moved[1]["points"] is initial[1]["points"]
    layout.frame.stop()
    layout.settle.stop()
    layout.deleteLater()
    app.processEvents()


def test_return_to_same_position_restores_exact_route(monkeypatch):
    app = QApplication.instance() or QApplication([])
    layout = EdgeMotion(None, lambda: None)
    jobs = []
    monkeypatch.setattr(layout.worker, "submit", lambda compute, apply: jobs.append((compute, apply)))
    windows = {"a": Window(0, 0), "b": Window(260, 50)}
    edges = [{"id": "ab", "from": "a", "to": "b", "fromSide": "right", "toSide": "left"}]
    layout.paths(edges, windows)
    compute, apply = jobs.pop()
    apply(compute())
    original = layout.paths(edges, windows)[0]["points"]
    layout.schedule(moving=True)
    windows["a"].bounds.translate(10, 5)
    layout.paths(edges, windows)
    windows["a"].bounds.translate(-10, -5)
    layout.paths(edges, windows)
    layout.settle.stop()
    layout.paths(edges, windows)
    compute, apply = jobs.pop()
    apply(compute())
    assert layout.paths(edges, windows)[0]["points"] == original
    layout.frame.stop()
    layout.deleteLater()
    app.processEvents()
