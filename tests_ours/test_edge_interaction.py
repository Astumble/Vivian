"""连线路径与 Windows 分层命中的回归测试。"""

from __future__ import annotations

import pytest
from PySide6.QtCore import QPoint, QRect
from PySide6.QtWidgets import QApplication

from native_app import edge_preview, edge_routes
from native_app.edge_window import EdgeWindow


class _Note:
    def __init__(self, note_id: str, rect: QRect) -> None:
        self.note_id = note_id
        self.rect = rect

    def frameGeometry(self) -> QRect:
        return self.rect

    def isVisible(self) -> bool:
        return True


@pytest.mark.parametrize("cursor, to_side", [((860, 200), "left"), ((862, 102), "top")])
def test_target_preview_matches_saved_edge(cursor: tuple[int, int], to_side: str) -> None:
    source = _Note("A", QRect(100, 100, 300, 200))
    target = _Note("B", QRect(700, 100, 320, 200))
    obstacle = _Note("C", QRect(510, 178, 64, 30))
    windows = {window.note_id: window for window in (source, target, obstacle)}
    edge = {"id": "A->B", "from": "A", "to": "B", "fromSide": "right", "toSide": to_side}

    preview = edge_preview.route_preview(windows, "A", "right", [(490, 75)], cursor, target)

    assert preview == edge_routes.route_edge(edge, source, target, windows)


def test_free_preview_rounds_automatic_bends_and_preserves_clicked_corner() -> None:
    source = _Note("A", QRect(100, 100, 300, 200))
    anchor = (500, 140)
    cursor = (680, 300)

    points = edge_preview.route_preview({"A": source}, "A", "right", [anchor], cursor, None)

    assert points[0] == (400, 200)
    assert points[-1] == cursor
    assert anchor in points
    assert any(484 < x < 500 and 184 < y < 200 for x, y in points)


def test_snap_preview_drops_outdated_routes(monkeypatch) -> None:
    jobs = []
    painted = []

    class PendingTasks:
        def __init__(self, parent, name):
            pass

        def submit(self, compute, apply):
            jobs.append((compute, apply))

    monkeypatch.setattr(edge_preview, "UiTasks", PendingTasks)
    source = _Note("A", QRect(100, 100, 300, 200))
    target = _Note("B", QRect(700, 100, 320, 200))
    windows = {"A": source, "B": target}
    first = edge_preview.snap_key(windows, "A", "right", (860, 200), target)
    latest = edge_preview.snap_key(windows, "A", "right", (862, 102), target)
    preview = edge_preview.SnapPreview(None, lambda: painted.append(preview.update(latest)))
    assert preview.update(first) is None
    assert preview.update(latest) is None
    assert len(jobs) == 1
    compute, apply = jobs.pop()
    apply(compute())
    assert not painted and len(jobs) == 1
    compute, apply = jobs.pop()
    apply(compute())
    assert painted == [edge_routes.settled_path(*latest)]
    assert preview.update(first) is None
    preview.update(None)
    compute, apply = jobs.pop()
    apply(compute())
    assert len(painted) == 1


def test_manual_dashes_leave_hit_pixels_and_keep_endpoint_holes(monkeypatch) -> None:
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    application = QApplication.instance() or QApplication([])
    line = EdgeWindow()
    points = [(x, 60) for x in range(40, 241, 4)]
    try:
        line.update_edge({"id": "A->B", "mode": "manual", "direction": "both"}, points)
        image = line.grab().toImage()
        local = line.mapFromGlobal
        alpha = [image.pixelColor(local(QPoint(x, 60))).alpha() for x in range(78, 202)]
        assert min(alpha) == 1
        assert max(alpha) >= 200
        assert image.pixelColor(local(QPoint(140, 70))).alpha() == 0
        for x in (40, 45, 235, 240):
            assert not line.mask().contains(local(QPoint(x, 60)))

        line.set_selected(True)
        assert line.mask().contains(local(QPoint(40, 60)))
        assert line.mask().contains(local(QPoint(240, 60)))
    finally:
        line.close()
        application.processEvents()
