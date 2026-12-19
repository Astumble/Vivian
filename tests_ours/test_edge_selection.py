"""edge_selection 的纯函数单测（无 Qt / 无窗口）：端点拖拽落到哪条边。"""

from __future__ import annotations

from native_app import edge_selection as selection

RECT = (100, 100, 400, 300)  # x 100..500, y 100..400


def handles_for(rect):
    """按 NoteWindow._layout_handles 的口径造 4 个连接点中心（贴边内 1px）。"""
    x, y, w, h = rect
    return {
        "top": (x + w // 2, y + 1),
        "bottom": (x + w // 2, y + h - 1),
        "left": (x + 1, y + h // 2),
        "right": (x + w - 1, y + h // 2),
    }


def test_side_distances_and_ranking():
    """四边距离按绝对差算，排名稳定（同距离按 top/bottom/left/right）。"""
    distances = selection.side_distances(RECT, (500, 250))
    assert distances == {"top": 150.0, "bottom": 150.0, "left": 400.0, "right": 0.0}
    assert selection.ranked_sides(RECT, (500, 250)) == ["right", "top", "bottom", "left"]


def test_handle_snap_within_24px():
    """落点离连接点 <=24px 时用该连接点的 side（吸附优先于最近边）。"""
    decision = selection.pick_side(RECT, (300, 118), "right", 60.0, handles_for(RECT))
    assert decision["reason"] == "handle-snap"
    assert decision["side"] == "top"
    assert decision["snap"]["side"] == "top"


def test_handle_snap_outside_radius_falls_back():
    """超过 24px 不吸附，回到最近边。"""
    decision = selection.pick_side(RECT, (300, 140), "right", 60.0, handles_for(RECT))
    assert decision["reason"] == "nearest"
    assert decision["side"] == "top"


def test_nearest_side_changes_value():
    """最近边与当前值不同：直接改成最近边。"""
    decision = selection.pick_side(RECT, (520, 250), "left", 60.0, None)
    assert decision["reason"] == "nearest"
    assert decision["side"] == "right"


def test_second_nearest_after_real_drag():
    """最近边就是当前值且拖拽 >20px：取第二近的边（保证"移动了就有变化"）。"""
    decision = selection.pick_side(RECT, (110, 250), "left", 40.0, None)
    assert decision["nearest"] == "left"
    assert decision["reason"] == "second-nearest"
    assert decision["side"] == decision["second"] != "left"


def test_small_drag_keeps_current_side():
    """拖拽 <=20px 且最近边就是当前值：维持原值（避免误触改飞）。"""
    decision = selection.pick_side(RECT, (110, 250), "left", 5.0, None)
    assert decision["reason"] == "unchanged"
    assert decision["side"] == "left"


def test_missing_current_side_uses_nearest():
    """数据里没有 fromSide（""）时用最近边，不参与"第二近边"逻辑。"""
    decision = selection.pick_side(RECT, (110, 250), "", 40.0, None)
    assert decision["reason"] == "nearest"
    assert decision["side"] == "left"


class _FakeWindow:
    """只有 frameGeometry 的窗口替身（target_side 只需要矩形）。"""

    def __init__(self, rect):
        from PySide6.QtCore import QRect

        self._rect = QRect(*rect)

    def frameGeometry(self):  # noqa: N802 - Qt 命名
        return self._rect


def test_target_side_prefers_facing_side_for_body_click():
    """点在目标正文中部：选朝向源的那条边（否则会生成 right→bottom 这种背对锚点）。"""
    source = _FakeWindow((120, 120, 420, 280))
    target = _FakeWindow((700, 160, 420, 280))
    assert selection.target_side(target, source, (910, 300)) == "left"


def test_target_side_keeps_nearest_edge_near_an_edge():
    """点到目标某条边 24px 内：尊重用户意图（最近边）。"""
    source = _FakeWindow((120, 120, 420, 280))
    target = _FakeWindow((700, 160, 420, 280))
    assert selection.target_side(target, source, (910, 170)) == "top"


def test_drag_distance():
    """按下/松手距离用欧氏距离（不是曼哈顿）。"""
    assert selection.drag_distance((0, 0), (3, 4)) == 5.0
