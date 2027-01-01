"""
edge_routes：controller 与 edge_router 之间的薄适配层（M13 阶段 1 F3）。

所属层：桌面外壳（native_app）。
上游调用者：connections.py 的 _edge_paths（每次 relayout 重算每条边的路径）。
下游依赖：edge_router（纯几何，不依赖 Qt）。

为什么要这一层：
    connections.py 只剩 2 行余量（硬约束 <=400 行），而"containment 退化"必须写一条
    含 note id 的 route-degenerate 日志；日志去重也需要状态。
    放在这里既不撑爆 controller，也不把日志塞进纯函数 router。

退化（containment）的定义见 edge_router.resolve_sides：两端锚点至少有一个落在对方
矩形内部，且四对边都找不到"两端锚点都在对方外部"的组合（包含/完全重叠）。
"""

from __future__ import annotations

import logging
from functools import lru_cache
from typing import Any

from native_app import edge_bezier, edge_router

LOG = logging.getLogger("vivian_agent.edge_routes")
_DEGENERATE: dict[str, str] = {}
# P1-2：路径缓存（内容签名 -> 点列）。拖动一个窗口时只有相关边需要重算贝塞尔。
_CACHE: dict[str, tuple[tuple, list[tuple[int, int]]]] = {}


def window_rect(window: Any) -> edge_router.Rect:
    """窗口的 frameGeometry → 路由口径 (x, y, w, h)。"""
    geometry = window.frameGeometry()
    return (geometry.x(), geometry.y(), geometry.width(), geometry.height())


def _obstacles(edge: dict[str, Any], windows: Any) -> list[edge_router.Rect]:
    """其它可见笔记窗口的矩形（弯线不能压到它们；两端笔记由 anchors 容差处理）。"""
    if not windows:
        return []
    skip = {str(edge.get("from") or ""), str(edge.get("to") or "")}
    rects = []
    for note_id, window in windows.items():
        if note_id in skip or not window.isVisible():
            continue
        rects.append(window_rect(window))
    return rects


def route_edge(edge: dict[str, Any], source: Any, target: Any, windows: Any = None) -> list[tuple[int, int]]:
    """算一条边的弯线（P1-1）；containment 退化时按边写一条 route-degenerate 日志。"""
    src_rect = window_rect(source)
    dst_rect = window_rect(target)
    src_side, dst_side, degenerate = edge_router.resolve_sides(
        src_rect, str(edge.get("fromSide") or ""), dst_rect, str(edge.get("toSide") or "")
    )
    edge_id = str(edge.get("id") or "")
    mark = src_side + "->" + dst_side
    if edge_id and degenerate:
        if _DEGENERATE.get(edge_id) != mark:
            _DEGENERATE[edge_id] = mark
            LOG.warning(
                "route-degenerate %s %s reason=containment sides=%s",
                edge.get("from"),
                edge.get("to"),
                mark,
            )
    elif edge_id:
        _DEGENERATE.pop(edge_id, None)
    obstacles = tuple(_obstacles(edge, windows)) if not degenerate else ()
    signature = (edge_id, src_rect, dst_rect, src_side, dst_side, degenerate, obstacles)
    cached = _CACHE.get(edge_id)
    if cached is not None and cached[0] == signature:
        return cached[1]
    points = settled_path(src_rect, src_side, dst_rect, dst_side, obstacles)
    _CACHE[edge_id] = (signature, points)
    return points


@lru_cache(maxsize=256)
def settled_path(src, from_side, dst, to_side, obstacles):
    """精确布线只接收几何快照，可在线程中执行。"""
    start, end, overlaps = edge_router.resolve_sides(src, from_side, dst, to_side)
    if overlaps:
        return edge_router.route(src, start, dst, end)
    return edge_bezier.curve(src, start, dst, end, obstacles)["points"]


def degenerate_edges() -> dict[str, str]:
    """当前处于 containment 退化的边（探针/报告用）。"""
    return dict(_DEGENERATE)


def reset_degenerate() -> None:
    """清空退化记录与路径缓存（删边后重测时用）。"""
    _DEGENERATE.clear()
    _CACHE.clear()
    settled_path.cache_clear()
