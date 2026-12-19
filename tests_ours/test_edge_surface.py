"""Check position reuse and real Windows per-pixel hit testing through moving edges."""
import ctypes
from ctypes import wintypes
import sys

import pytest
from PySide6.QtCore import QPoint, QRect
from PySide6.QtWidgets import QApplication

from native_app.edge_surface import surface_bounds
from native_app.edge_window import EdgeWindow


def test_surface_reuses_bounds_and_releases_unused_space():
    points = [(-200, 100), (60, 150)]
    bounds = surface_bounds(points, [], QRect(), reuse=True)
    assert surface_bounds([(-190, 108), (64, 142)], [], bounds, reuse=True) == bounds
    small = surface_bounds([(-40, 100), (-20, 102)], [], bounds, reuse=True)
    assert small.width() < bounds.width()
    assert surface_bounds(points, [(85, 5)], small, reuse=True).contains(QPoint(85, 5))


@pytest.mark.skipif(sys.platform != "win32", reason="Win32 desktop hit-test")
def test_moving_native_edge_releases_old_ink_and_dash_gaps_stay_clickable():
    app = QApplication.instance() or QApplication([])
    if app.platformName() != "windows":
        pytest.skip("requires a native Windows surface")
    line = EdgeWindow()
    line.set_pinned(True)
    user = ctypes.windll.user32
    user.WindowFromPoint.argtypes = [wintypes.POINT]
    user.WindowFromPoint.restype = wintypes.HWND
    s = app.primaryScreen().availableGeometry().center()
    x, y = s.x() - 100, s.y()
    edge = {"id": "line", "mode": "manual", "direction": "both"}

    def hit(dx, dy):
        local = line.mapFromGlobal(QPoint(x + dx, y + dy))
        ratio = line.devicePixelRatioF()
        pt = wintypes.POINT(round(local.x() * ratio), round(local.y() * ratio))
        hwnd = int(line.winId())
        assert user.ClientToScreen(wintypes.HWND(hwnd), ctypes.byref(pt))
        return user.WindowFromPoint(pt) == hwnd

    def paint():
        line.repaint()
        app.processEvents()
        ctypes.windll.dwmapi.DwmFlush()

    try:
        line.update_edge(edge, [(x, y), (x + 200, y)])
        line.show()
        paint()
        assert all(hit(dx, 0) for dx in range(25, 175))
        assert not hit(0, 0) and not hit(100, 12)
        previous = line.geometry()
        line.update_edge(edge, [(x, y + 24), (x + 200, y + 24)])
        paint()
        assert line.geometry() == previous
        assert all(not hit(dx, 0) and hit(dx, 24) for dx in range(25, 175))
        line.set_selected(True)
        paint()
        assert hit(0, 24)
        line.set_selected(False)
        paint()
        assert not hit(0, 24)
    finally:
        line.close()
        app.processEvents()
