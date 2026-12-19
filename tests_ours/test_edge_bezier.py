"""edge_bezier 的纯几何单测（无 Qt）：弯线经过锚点、不进入任何笔记矩形。"""

from __future__ import annotations

import math

import pytest

from native_app import edge_bezier, edge_router


def assert_passes_through(points, start, end) -> None:
    """首末点必须就是两端锚点（取整误差 <=1px）。"""
    assert abs(points[0][0] - start[0]) <= 1 and abs(points[0][1] - start[1]) <= 1
    assert abs(points[-1][0] - end[0]) <= 1 and abs(points[-1][1] - end[1]) <= 1


def assert_clear(points, rects, anchors, tol: float = 4.0) -> None:
    """采样点不得进入任何矩形内部（锚点 tol 内豁免）——与实现在测试侧独立复算。"""
    for point in points:
        if min(math.dist(point, anchor) for anchor in anchors) <= tol:
            continue
        for x, y, w, h in rects:
            inside = x + tol < point[0] < x + w - tol and y + tol < point[1] < y + h - tol
            assert not inside, "弯线进入矩形内部: %r rect=%r" % (point, (x, y, w, h))


def straight_line_deviation(points) -> float:
    """中点到"首末连线"的最大距离（用来证明是弯线而不是直线）。"""
    start, end = points[0], points[-1]
    length = math.hypot(end[0] - start[0], end[1] - start[1]) or 1.0
    worst = 0.0
    for point in points:
        # 点到直线距离
        area = abs((end[0] - start[0]) * (start[1] - point[1]) - (start[0] - point[0]) * (end[1] - start[1]))
        worst = max(worst, area / length)
    return worst


def test_curve_starts_and_ends_at_anchors() -> None:
    """首末采样点必须落在两端锚点上（边真的连到笔记）。"""
    src, dst = (100, 300, 300, 200), (700, 300, 300, 200)
    for src_side, dst_side in (("right", "left"), ("bottom", "top"), ("top", "right")):
        result = edge_bezier.curve(src, src_side, dst, dst_side)
        start = edge_router.side_mid(src, src_side)
        end = edge_router.side_mid(dst, dst_side)
        assert_passes_through(result["points"], start, end)


def test_curve_is_actually_bent() -> None:
    """不是直线：中点离弦 >= 8px（旧正交折线已被替换成贝塞尔）。"""
    src, dst = (100, 300, 300, 200), (700, 300, 300, 200)
    result = edge_bezier.curve(src, "right", dst, "left")
    assert result["kind"] == "bezier"
    assert straight_line_deviation(result["points"]) >= 8.0


@pytest.mark.parametrize(
    "src,dst,src_side,dst_side",
    [
        ((100, 300, 300, 200), (700, 300, 300, 200), "right", "left"),
        ((300, 100, 300, 200), (300, 600, 300, 200), "bottom", "top"),
        ((100, 100, 300, 200), (700, 500, 300, 200), "right", "top"),
        ((700, 500, 300, 200), (100, 100, 300, 200), "left", "bottom"),
        ((100, 300, 300, 200), (700, 320, 300, 200), "right", "left"),
    ],
)
def test_curve_avoids_both_note_rects(src, dst, src_side, dst_side) -> None:
    """给定两矩形与锚点：采样点不进入任何矩形（含端点 4px 容差）。"""
    result = edge_bezier.curve(src, src_side, dst, dst_side)
    anchors = (edge_router.side_mid(src, src_side), edge_router.side_mid(dst, dst_side))
    assert_clear(result["points"], [src, dst], anchors)
    assert_passes_through(result["points"], anchors[0], anchors[1])


def test_curve_avoids_a_third_window() -> None:
    """中间还压着第三篇笔记：弯线必须绕开它（障碍矩形参与避让）。"""
    src, dst = (100, 300, 300, 200), (900, 300, 300, 200)
    obstacle = (520, 250, 220, 300)
    result = edge_bezier.curve(src, "right", dst, "left", [obstacle])
    anchors = (edge_router.side_mid(src, "right"), edge_router.side_mid(dst, "left"))
    assert_clear(result["points"], [src, dst, obstacle], anchors)


def test_curve_falls_back_to_rounded_lane_when_bezier_blocked() -> None:
    """两侧鼓包都被挡：改用外侧 lane + 圆角，且兜底同样不进入任何矩形。"""
    src, dst = (100, 300, 300, 200), (700, 300, 300, 200)
    above = (450, 330, 220, 60)
    below = (450, 410, 220, 60)
    result = edge_bezier.curve(src, "right", dst, "left", [above, below])
    assert result["kind"] in ("rounded-lane", "lane"), result["kind"]
    assert result["blocked"] is False
    anchors = (edge_router.side_mid(src, "right"), edge_router.side_mid(dst, "left"))
    assert_clear(result["points"], [src, dst, above, below], anchors)


def test_curve_sampling_density() -> None:
    """绘制采样 <= 6px（4px 目标 + 取整误差），否则 mask/绘制会太稀。"""
    src, dst = (100, 300, 300, 200), (900, 300, 300, 200)
    points = edge_bezier.curve(src, "right", dst, "left")["points"]
    gaps = [math.dist(points[index - 1], points[index]) for index in range(1, len(points))]
    assert max(gaps) <= 6.0


def test_containment_still_generates_a_path() -> None:
    """包含关系（锚点在对方内部）也要出路径，不抛异常（F3 已记录的已知限制）。"""
    src, dst = (200, 200, 200, 150), (100, 100, 600, 500)
    result = edge_bezier.curve(src, "right", dst, "left")
    anchors = (edge_router.side_mid(src, "right"), edge_router.side_mid(dst, "left"))
    assert_passes_through(result["points"], anchors[0], anchors[1])
