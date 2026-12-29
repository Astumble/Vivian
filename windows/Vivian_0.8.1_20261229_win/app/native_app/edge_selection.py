"""
edge_selection：端点拖拽落点 → 用哪条边(side)（M13 阶段 1 F1）。

所属层：桌面外壳（native_app）。
上游调用者：connector.SelectionKeys.patch_endpoint（端点松手 PATCH fromSide/toSide）。
下游依赖：只依赖窗口几何与连接点坐标（ConnectorHandle），不依赖 Qt 事件系统。

为什么单独成文件：
    connections.py 只剩 2 行余量（硬约束 <=400 行），而"吸附连接点 → 最近边 →
    第二近边"这条规则必须能被单测直接调用（不启动 GUI），所以抽成纯函数。

规则（docs/M13-STAGE1-FIX2-PROMPT.md F1）：
    1. 落点离任一连接点 <= 24px：直接用该连接点的 side（吸附）；
    2. 否则取落点最近的边；
    3. 若最近边 == 当前 side 且拖拽距离 > 20px，取第二近的边
       （用户移动了就必须有变化，不能"拖了没变"）；
    4. 拖拽距离 <= 20px 且最近边就是当前值：维持原值（避免误触把线改飞）。
"""

from __future__ import annotations

import math
from typing import Any

from native_app import edge_router

SIDES = ("top", "right", "bottom", "left")
HANDLE_SNAP_PX = 24.0
MIN_DRAG_PX = 20.0


def drag_distance(origin: tuple[int, int], point: tuple[int, int]) -> float:
    """按下到松手的欧氏距离（像素）。"""
    return math.hypot(point[0] - origin[0], point[1] - origin[1])


def side_distances(rect: tuple[int, int, int, int], point: tuple[int, int]) -> dict[str, float]:
    """点到矩形四条边的距离（rect 用路由口径 (x, y, w, h)）。"""
    x, y, w, h = rect
    px, py = int(point[0]), int(point[1])
    return {
        "top": float(abs(py - y)),
        "bottom": float(abs(py - (y + h))),
        "left": float(abs(px - x)),
        "right": float(abs(px - (x + w))),
    }


def ranked_sides(rect: tuple[int, int, int, int], point: tuple[int, int]) -> list[str]:
    """按距离从近到远排好的四条边（同距离保持 top/bottom/left/right 的固定顺序）。"""
    distances = side_distances(rect, point)
    return sorted(SIDES, key=lambda side: (distances[side], SIDES.index(side)))


def _rect_of(window: Any) -> tuple[int, int, int, int]:
    """窗口 frameGeometry → (x, y, w, h)。"""
    rect = window.frameGeometry()
    return (rect.x(), rect.y(), rect.width(), rect.height())


def target_side(target: Any, source: Any, point: tuple[int, int], threshold: float = 24.0) -> str:
    """
    单击目标笔记时选锚点边（P2 打磨，纯函数便于单测）。

    规则：
        · 落点离目标某条边 <= 24px：尊重用户意图，用最近边；
        · 点在正文中部：用"朝向源窗口"的那条边（否则会出现 right→bottom 这类
          锚点互相背对、只能走外侧 lane 的折线，看起来像没改成弯线）。
    """
    geometry = _rect_of(target)
    distances = side_distances(geometry, point)
    nearest = min(distances, key=distances.get)
    if distances[nearest] <= threshold:
        return nearest
    _, facing, _ = edge_router.resolve_sides(_rect_of(source), "", geometry, "")
    return facing


def handle_sides(window: Any) -> dict[str, tuple[int, int]]:
    """窗口 4 个连接点的全局坐标（ConnectorHandle 是子控件，用 mapToGlobal 取中心）。"""
    points: dict[str, tuple[int, int]] = {}
    for side, handle in (getattr(window, "_handles", None) or {}).items():
        if side not in SIDES or handle is None:
            continue
        center = handle.mapToGlobal(handle.rect().center())
        points[str(side)] = (int(center.x()), int(center.y()))
    return points


def pick_side(
    rect: tuple[int, int, int, int],
    point: tuple[int, int],
    current_side: str = "",
    dragged: float = 0.0,
    handles: dict[str, tuple[int, int]] | None = None,
) -> dict[str, Any]:
    """
    决定端点松手后这条边应该用哪条 side。

    参数：
        rect: 端点所属笔记窗口 (x, y, w, h)（屏幕逻辑坐标）。
        point: 松手位置 (x, y)。
        current_side: 当前 fromSide/toSide（""=数据里没有）。
        dragged: 按下到松手的欧氏距离（像素）。
        handles: {side: (x, y)}，端点所属窗口的连接点全局坐标（可为 None）。

    返回：
        dict：side / reason / nearest / second / distances / snap。
        reason ∈ handle-snap / nearest / second-nearest / unchanged。
    """
    distances = side_distances(rect, point)
    ranked = ranked_sides(rect, point)
    best: tuple[float, str, tuple[int, int]] | None = None
    for side, center in (handles or {}).items():
        if side not in SIDES:
            continue
        distance = math.hypot(point[0] - center[0], point[1] - center[1])
        if distance <= HANDLE_SNAP_PX and (best is None or distance < best[0]):
            best = (distance, str(side), center)
    nearest, second = ranked[0], ranked[1]
    result: dict[str, Any] = {
        "nearest": nearest,
        "second": second,
        "distances": distances,
        "snap": None,
    }
    if best is not None:
        result.update({"side": best[1], "reason": "handle-snap",
                       "snap": {"side": best[1], "distance": round(best[0], 2), "point": list(best[2])}})
        return result
    if current_side in SIDES and nearest == current_side and dragged > MIN_DRAG_PX:
        result.update({"side": second, "reason": "second-nearest"})
        return result
    if current_side in SIDES and nearest == current_side:
        result.update({"side": current_side, "reason": "unchanged"})
        return result
    result.update({"side": nearest, "reason": "nearest"})
    return result
