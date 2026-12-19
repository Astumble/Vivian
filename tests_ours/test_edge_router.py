"""edge_router 的纯几何单测（无 Qt / 无窗口）。"""

from __future__ import annotations

import pytest

from native_app import edge_router as router


def assert_orthogonal(points):
    """每段必须水平或垂直。"""
    for index in range(1, len(points)):
        ax, ay = points[index - 1]
        bx, by = points[index]
        assert ax == bx or ay == by, "非正交线段: %r -> %r" % (points[index - 1], points[index])


def assert_no_interior(points, *rects):
    """线段不得穿过给定矩形内部（router 自己的判定函数，测试复用）。"""
    for index in range(1, len(points)):
        for rect in rects:
            assert not router._segment_hits_rect(points[index - 1], points[index], rect), (
                "线段穿过矩形内部: %r -> %r rect=%r" % (points[index - 1], points[index], rect)
            )


def test_target_below_uses_bottom_top():
    """目标在下方：自动选 bottom→top。"""
    src, dst = (100, 100, 440, 400), (100, 700, 440, 400)
    assert router.choose_sides(src, dst) == ("bottom", "top")
    points = router.route(src, "", dst, "")
    assert points[0] == router.side_mid(src, "bottom")
    assert points[-1] == router.side_mid(dst, "top")
    assert_orthogonal(points)
    assert_no_interior(points, src, dst)


def test_target_right_uses_right_left():
    """目标在右方：自动选 right→left，且同轴时退化为直线。"""
    src, dst = (100, 300, 440, 400), (700, 300, 440, 400)
    assert router.choose_sides(src, dst) == ("right", "left")
    points = router.route(src, "", dst, "")
    assert points[0] == (540, 500)
    assert points[-1] == (700, 500)
    assert_orthogonal(points)
    # 同轴：只应该有一段水平线
    assert len(points) == 2


def test_target_above_uses_top_bottom():
    """目标在上方：top→bottom。"""
    src, dst = (100, 700, 440, 400), (100, 100, 440, 400)
    assert router.choose_sides(src, dst) == ("top", "bottom")
    points = router.route(src, "", dst, "")
    assert points[0] == router.side_mid(src, "top")
    assert points[-1] == router.side_mid(dst, "bottom")
    assert_orthogonal(points)


def test_target_left_uses_left_right():
    """目标在左方：left→right。"""
    src, dst = (700, 300, 440, 400), (100, 300, 440, 400)
    assert router.choose_sides(src, dst) == ("left", "right")
    points = router.route(src, "", dst, "")
    assert points[0] == (700, 500)
    assert points[-1] == (540, 500)
    assert_orthogonal(points)


def test_target_right_down_prefers_vertical():
    """右下同时成立：纵向优先（bottom→top），这是产品 #5 的显式规则。"""
    src, dst = (100, 100, 440, 400), (700, 700, 440, 400)
    assert router.choose_sides(src, dst) == ("bottom", "top")
    points = router.route(src, "", dst, "")
    assert points[0] == router.side_mid(src, "bottom")
    assert points[-1] == router.side_mid(dst, "top")
    assert_orthogonal(points)
    assert_no_interior(points, src, dst)


def test_explicit_sides_are_respected():
    """显式 fromSide/toSide 以数据为准（即使不是自然相对边）。"""
    src, dst = (100, 100, 440, 400), (700, 500, 440, 400)
    points = router.route(src, "top", dst, "right")
    assert points[0] == router.side_mid(src, "top")
    assert points[-1] == router.side_mid(dst, "right")
    assert_orthogonal(points)


def test_margin_stub_length():
    """拖拽预览：第一段必须是沿源边外法线走 margin 的引脚。"""
    src = (100, 100, 440, 400)
    anchor = router.side_mid(src, "right")
    points = router.route_to_point(src, "right", (anchor[0] + 18, 800), margin=18)
    assert points[0] == anchor
    assert points[1] == (anchor[0] + 18, anchor[1])


def test_overlapping_rects_switch_to_external_anchors():
    """两轴都重叠：中心偏移较大的轴给出 right->left，但锚点落在对方矩形内，必须换边。"""
    src, dst = (100, 100, 440, 400), (300, 200, 440, 400)
    assert router.choose_sides(src, dst) == ("right", "left")
    # 位置规则给出的这一对锚点在对方矩形内部，正是 F3 要修的"拖了看不出变化"的几何来源
    assert router.side_inside(src, "right", dst)
    assert router.side_inside(dst, "left", src)
    src_side, dst_side, degenerate = router.resolve_sides(src, "", dst, "")
    assert (src_side, dst_side) != ("right", "left")
    assert degenerate is False
    assert not router.side_inside(src, src_side, dst)
    assert not router.side_inside(dst, dst_side, src)
    points = router.route(src, "", dst, "")
    assert points[0] == router.side_mid(src, src_side)
    assert points[-1] == router.side_mid(dst, dst_side)
    assert_orthogonal(points)
    assert_no_interior(points, src, dst)
    assert path_corners(points) <= 4


def test_resolve_sides_covers_t1_t2_overlap():
    """T1/T2 真实重叠（横竖都压住）：换边后路径仍不进入两端矩形。"""
    src, dst = (100, 120, 360, 260), (260, 160, 360, 260)
    assert router.choose_sides(src, dst) == ("right", "left")
    src_side, dst_side, degenerate = router.resolve_sides(src, "", dst, "")
    assert degenerate is False
    assert (src_side, dst_side) == ("top", "bottom")
    points = router.route(src, "", dst, "")
    assert_orthogonal(points)
    assert_no_interior(points, src, dst)
    assert path_corners(points) <= 4


def test_containment_is_degenerate_but_generatable():
    """
    包含关系（小矩形完全在大矩形内）：四条边中点全部落在对方内部，几何上不可避免。

    这是 docs/m13-stage0.md §13.4 记录的已知限制：这里只断言"能生成、正交、拐角 <=4、
    不抛异常、两端锚点就是解析出来的边"，**不**断言"不进入矩形"（那会是假测试）。
    """
    src, dst = (200, 200, 200, 150), (100, 100, 600, 500)
    for side in router.SIDES:
        assert router.side_inside(src, side, dst), "containment 前提不成立: %s" % side
    src_side, dst_side, degenerate = router.resolve_sides(src, "", dst, "")
    assert degenerate is True
    # 退化时仍按 choose_sides 的"中心偏移较大轴"取边（此处 dx=100 > dy=75 -> 横向）
    assert (src_side, dst_side) == router.choose_sides(src, dst)
    points = router.route(src, "", dst, "")
    assert_orthogonal(points)
    assert points[0] == router.side_mid(src, src_side)
    assert points[-1] == router.side_mid(dst, dst_side)
    assert path_corners(points) <= 4
    # 已知限制本身要可见：锚点确实落在对方内部
    assert router.side_inside(src, src_side, dst)


def test_explicit_sides_report_degenerate_without_rewriting():
    """显式边优先：即使锚点在对方矩形内也不偷改，但要把退化标出来（供日志记录）。"""
    src, dst = (200, 200, 200, 150), (100, 100, 600, 500)
    src_side, dst_side, degenerate = router.resolve_sides(src, "right", dst, "left")
    assert (src_side, dst_side) == ("right", "left")
    assert degenerate is True
    points = router.route(src, "right", dst, "left")
    assert_orthogonal(points)
    assert points[0] == router.side_mid(src, "right")
    assert points[-1] == router.side_mid(dst, "left")


def test_zero_distance_identical_rects():
    """零距离（完全重合）：不抛异常、正交、端点是自动选边的两个锚点。"""
    rect = (400, 400, 440, 400)
    src_side, dst_side = router.choose_sides(rect, rect)
    points = router.route(rect, "", rect, "")
    assert_orthogonal(points)
    assert points[0] == router.side_mid(rect, src_side)
    assert points[-1] == router.side_mid(rect, dst_side)


def test_route_to_point_is_orthogonal():
    """拖拽预览：从锚点到鼠标点正交、末点就是鼠标点。"""
    src = (100, 100, 440, 400)
    points = router.route_to_point(src, "right", (900, 800))
    assert points[0] == router.side_mid(src, "right")
    assert points[-1] == (900, 800)
    assert_orthogonal(points)


@pytest.mark.parametrize(
    "src,dst,expected",
    [
        ((0, 0, 400, 300), (0, 500, 400, 300), ("bottom", "top")),
        ((0, 0, 400, 300), (500, 0, 400, 300), ("right", "left")),
        ((0, 500, 400, 300), (0, 0, 400, 300), ("top", "bottom")),
        ((500, 0, 400, 300), (0, 0, 400, 300), ("left", "right")),
        ((0, 0, 400, 300), (500, 500, 400, 300), ("bottom", "top")),
    ],
)
def test_choose_sides_parametrized(src, dst, expected):
    """锚点方向的五组参数化用例（对应验收 #5）。"""
    assert router.choose_sides(src, dst) == expected

def path_corners(points):
    """折线的拐角数（去掉首尾端点后剩下的顶点数）。"""
    return max(0, len(points) - 2)


def path_length(points):
    """折线的曼哈顿长度。"""
    total = 0
    for index in range(1, len(points)):
        ax, ay = points[index - 1]
        bx, by = points[index]
        total += abs(bx - ax) + abs(by - ay)
    return total


def union_perimeter(src, dst):
    """两矩形并集的周长（用于约束"绕行不能太大"）。"""
    left = min(src[0], dst[0])
    top = min(src[1], dst[1])
    right = max(src[0] + src[2], dst[0] + dst[2])
    bottom = max(src[1] + src[3], dst[1] + dst[3])
    return 2 * ((right - left) + (bottom - top))


@pytest.mark.parametrize(
    "src,dst",
    [
        # 水平方向重叠、垂直分开（T1/T2 的真实场景）
        ((100, 100, 440, 300), (300, 520, 440, 300)),
        # 垂直方向重叠、水平分开
        ((100, 100, 440, 300), (620, 300, 440, 300)),
        # 完全重叠（同位置同大小）
        ((100, 100, 440, 300), (100, 100, 440, 300)),
        # 零距离（贴边，x 投影含 0 间距重叠）
        ((100, 100, 440, 300), (540, 100, 440, 300)),
    ],
)
def test_overlap_cases_no_interior_corners_and_length(src, dst):
    """追加要求 C：重叠路由不得穿矩形、拐角 ≤4、长度受约束。"""
    sides = router.choose_sides(src, dst)
    points = router.route(src, "", dst, "")
    assert_orthogonal(points)
    assert_no_interior(points, src, dst)
    assert path_corners(points) <= 4, "拐角过多: %r" % (points,)
    assert path_length(points) <= union_perimeter(src, dst) + 18 * 4, "绕行过长: %r" % (points,)


def test_overlap_prefers_vertical_when_horizontal_overlap():
    """x 投影重叠（T1/T2 场景）时优先 bottom→top，不再绕到左边。"""
    src, dst = (100, 100, 440, 300), (300, 520, 440, 300)
    assert router.choose_sides(src, dst) == ("bottom", "top")
    points = router.route(src, "", dst, "")
    assert points[0] == router.side_mid(src, "bottom")
    assert points[-1] == router.side_mid(dst, "top")


def point_on_path(point, points):
    """点是否落在折线（含线段内部）上。"""
    for index in range(1, len(points)):
        (ax, ay), (bx, by) = points[index - 1], points[index]
        if ax == bx == point[0] and min(ay, by) <= point[1] <= max(ay, by):
            return True
        if ay == by == point[1] and min(ax, bx) <= point[0] <= max(ax, bx):
            return True
    return False


def test_route_through_keeps_anchors():
    """EDA 预览：路径必须经过已放下的锚点，且末点是光标。"""
    src = (100, 100, 440, 300)
    anchors = [(700, 200), (700, 500)]
    points = router.route_through(src, "right", anchors, (900, 500), margin=18)
    assert_orthogonal(points)
    assert points[0] == router.side_mid(src, "right")
    assert points[-1] == (900, 500)
    for anchor in anchors:
        assert point_on_path(anchor, points), "锚点未落在路径上: %r" % (anchor,)

