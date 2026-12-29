"""
edge_layers：连线显隐三态（normal / pinned / hidden）的取值与线窗同步。

所属层：桌面外壳（native_app）。
上游调用者：connections.py（2s 轮询 + relayout）。
下游依赖：无（纯函数 + 一个 set_pinned 调用）。

为什么单独成文件：
    connections.py 已到 400 行硬约束；三态推导与旧数据迁移口径放在这里，
    也方便纯函数单测（tests_ours/test_edge_layers.py）。
"""

from __future__ import annotations

from typing import Any

LAYERS = ("normal", "pinned", "hidden")


def layer_of(edge: dict[str, Any]) -> str:
    """取一条边的 layer；旧数据只有 hidden 布尔（true→hidden，false→normal）。"""
    layer = str(edge.get("layer") or "")
    if layer in LAYERS:
        return layer
    return "hidden" if edge.get("hidden") else "normal"


def visible_edges(rows: list[Any]) -> list[dict[str, Any]]:
    """过滤掉 hidden 与非法行（normal/pinned 才建线窗）。"""
    return [row for row in rows if isinstance(row, dict) and layer_of(row) != "hidden"]


def apply_layer(window: Any, edge: dict[str, Any]) -> None:
    """把 layer 同步到线窗（pinned 置顶；normal 允许被笔记盖住）。"""
    window.set_pinned(layer_of(edge) == "pinned")
