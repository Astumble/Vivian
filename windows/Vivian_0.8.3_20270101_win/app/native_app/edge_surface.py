"""Keep the native backing surface stable while endpoints move in logical pixels."""
from PySide6.QtCore import QRect
from PySide6.QtGui import QRegion

from native_app.edge_mask import circle_region, ENDPOINT_HOLE


def surface_bounds(points, anchors, current, *, reuse, padding=12):
    xs, ys = zip(*(points + anchors)) if anchors else zip(*points)
    left, top = min(xs) - padding, min(ys) - padding
    width, height = max(xs) - left + padding, max(ys) - top + padding
    tight = QRect(left, top, width, height)
    if not reuse:
        return tight
    # Small moves only change the ink. Bound slack on all sides so a formerly
    # long edge can shrink again, including when crossing a negative screen origin.
    slack = 48
    if current.contains(tight) and current.width() <= width + 3 * slack and current.height() <= height + 3 * slack:
        return current
    return tight.adjusted(-slack, -slack, slack, slack)


def ink_clip(rect, points, selected):
    region = QRegion(rect)
    if not selected:
        for endpoint in (points[0], points[-1]):
            region -= circle_region(endpoint, ENDPOINT_HOLE)
    return region
