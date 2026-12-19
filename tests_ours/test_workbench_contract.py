"""
契约测试：note / edge / zone 的字段校验、上限与 fail-closed 规则。

所属层：测试（tests_ours）。
"""

from __future__ import annotations

import pytest

from vivian_agent.shared.errors import WorkbenchError
from vivian_agent.workbench import contract


def test_note_id_and_zone_id_reject_path_traversal() -> None:
    """笔记 id 会拼进目录路径：../ 这类输入必须被挡在契约层。"""
    assert contract.valid_note_id("n-20261017-abcd1234") is True
    assert contract.valid_note_id("../evil") is False
    assert contract.valid_note_id("n/a") is False
    assert contract.valid_zone_id("z-20261017-abcd1234") is True
    assert contract.valid_zone_id("../zone") is False


def test_layout_is_clamped_not_trusted() -> None:
    """前端传脏布局时夹到合法区间，而不是把画布坐标写坏。"""
    layout = contract.normalize_layout({"x": -5, "y": "abc", "w": 50, "h": 5000, "z": -2})
    assert layout == {"x": 0, "y": 24, "w": 240, "h": 900, "z": 1}


def test_meta_normalizes_visibility_and_missing_fields() -> None:
    """旧 meta 缺字段/两真并存时，normalize_meta 给出确定的三档显隐。"""
    meta = contract.normalize_meta({"title": "", "pinned": True, "hidden": True}, "n-20261017-aaaa1111")
    assert meta["title"] == "未命名笔记"
    assert meta["hidden"] is True
    assert meta["pinned"] is False
    assert meta["zone_id"] == contract.DEFAULT_ZONE_ID


def test_edge_rejects_bad_endpoints_modes_and_self_loop() -> None:
    """箭头端点必须真实存在；自环/未知 mode 一律拒绝。"""
    note_ids = {"n-20261017-aaaa1111", "n-20261017-bbbb2222"}
    edge = contract.normalize_edge({"from": "n-20261017-aaaa1111", "to": "n-20261017-bbbb2222", "mode": "auto"}, note_ids)
    assert edge["id"].endswith("->n-20261017-bbbb2222")
    assert edge["maxHops"] == 8
    with pytest.raises(WorkbenchError):
        contract.normalize_edge({"from": "n-20261017-aaaa1111", "to": "n-20261017-aaaa1111"}, note_ids)
    with pytest.raises(WorkbenchError):
        contract.normalize_edge({"from": "n-20261017-aaaa1111", "to": "n-20261017-bbbb2222", "mode": "turbo"}, note_ids)
    with pytest.raises(WorkbenchError):
        contract.normalize_edge({"from": "n-20261017-aaaa1111", "to": "n-missing-9999"}, note_ids)


def test_edge_accepts_connector_side_anchors() -> None:
    """C2'：四边连接点锚点是可选的视觉字段；非法 side 必须拒绝。"""
    note_ids = {"n-20261017-aaaa1111", "n-20261017-bbbb2222"}
    edge = contract.normalize_edge(
        {"from": "n-20261017-aaaa1111", "to": "n-20261017-bbbb2222", "fromSide": "right", "toSide": "left"},
        note_ids,
    )
    assert edge["fromSide"] == "right" and edge["toSide"] == "left"
    plain = contract.normalize_edge({"from": "n-20261017-aaaa1111", "to": "n-20261017-bbbb2222"}, note_ids)
    assert plain["fromSide"] == "" and plain["toSide"] == ""
    with pytest.raises(WorkbenchError):
        contract.normalize_edge(
            {"from": "n-20261017-aaaa1111", "to": "n-20261017-bbbb2222", "fromSide": "middle"},
            note_ids,
        )


def test_note_color_is_ui_only_and_fail_closed() -> None:
    """C6'：笔记颜色只允许契约内的视觉标记；未知颜色降为空，不参与权限。"""
    note = contract.normalize_meta({"title": "彩色", "color": "purple"}, "n-20261017-aaaa1111")
    assert note["color"] == "purple" and note["zone_id"] == contract.DEFAULT_ZONE_ID
    bad = contract.normalize_meta({"title": "彩色", "color": "#ff0000"}, "n-20261017-aaaa1111")
    assert bad["color"] == ""


def test_zone_capability_fail_closed() -> None:
    """未知档位一律降为 readonly（R1.3：颜色只是外衣，档位才是契约）。"""
    zone = contract.normalize_zone({"name": "x", "capability": "root", "paths": []}, "z-20261017-cccc3333")
    assert zone["capability"] == "readonly"
    assert zone["paths"] == ["."]


def test_default_tabs_are_real_markdown() -> None:
    """新建笔记时三份 md 的初始内容（md 是唯一真相）。"""
    tabs = contract.default_tabs("A 笔记")
    assert tabs["task"].startswith("# A 笔记")
    assert "只追加" in tabs["log"]
