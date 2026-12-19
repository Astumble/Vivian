"""
P0-A：三态取值与旧数据迁移（native_app.edge_layers，纯函数）。

所属层：测试（tests_ours）。
"""

from __future__ import annotations

from native_app import edge_layers


def test_layer_of_reads_layer_and_migrates_hidden() -> None:
    assert edge_layers.layer_of({"layer": "pinned"}) == "pinned"
    assert edge_layers.layer_of({"layer": "hidden", "hidden": True}) == "hidden"
    assert edge_layers.layer_of({"hidden": True}) == "hidden"
    assert edge_layers.layer_of({"hidden": False}) == "normal"
    assert edge_layers.layer_of({}) == "normal"
    assert edge_layers.layer_of({"layer": "bogus", "hidden": True}) == "hidden"


def test_visible_edges_drops_hidden_and_non_dicts() -> None:
    rows = [
        {"id": "a->b", "layer": "normal"},
        {"id": "b->c", "layer": "pinned"},
        {"id": "c->d", "layer": "hidden"},
        {"id": "d->e", "hidden": True},
        "not-a-dict",
    ]
    assert [row["id"] for row in edge_layers.visible_edges(rows)] == ["a->b", "b->c"]


class _Window:
    """记录 set_pinned 调用的假线窗。"""

    def __init__(self) -> None:
        self.pinned = None

    def set_pinned(self, value: bool) -> None:
        self.pinned = value


def test_apply_layer_syncs_pinned() -> None:
    window = _Window()
    edge_layers.apply_layer(window, {"layer": "pinned"})
    assert window.pinned is True
    edge_layers.apply_layer(window, {"layer": "normal"})
    assert window.pinned is False
