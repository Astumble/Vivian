"""
edge_bezier：连线主路径 = 二次贝塞尔 + 避障采样（M13 P1-1）。

所属层：桌面外壳（native_app）。
上游调用者：edge_routes.route_edge（每次 relayout 重算）。
下游依赖：edge_router（锚点/选边/外侧 lane 兜底），不依赖 Qt。

规则（docs/M13-FINAL-UI-PROMPT.md §7）：
    1. 控制点 = 两端锚点中点沿法线偏移 min(48, 0.18*弦长)；auto/manual/预览的线型颜色在 edge_window；
    2. 每 4px 采样一次；采样点不得进入任何笔记矩形（端点 4px 容差）；
    3. 进入矩形时依次尝试：翻转法线 → 偏移×1.6 → 偏移×2.2（共 6 次）；
    4. 仍不行就用外侧 lane 的正交路径 + 圆角化兜底，兜底同样要过"不进矩形"检查；
    5. 连兜底都被挡住时返回 blocked=True（调用方记日志，绝不谎报"已经绕开"）。

为什么 mask 用更稀的采样：
    4px 采样直接喂 QRegion 会让每条边每帧做上百次矩形并集；mask 用 12px 采样
    （弦高误差 < 0.5px）就够，绘制仍用 4px 采样。
"""

from __future__ import annotations

import math

from native_app import edge_router

Point = tuple[float, float]
Rect = tuple[int, int, int, int]
TOLERANCE = 4.0
DRAW_STEP = 4.0
MASK_STEP = 12.0
MAX_OFFSET = 48.0


def _normal(a: Point, b: Point) -> tuple[tuple[float, float], float]:
    """弦的单位法线与长度。"""
    dx, dy = b[0] - a[0], b[1] - a[1]
    length = math.hypot(dx, dy) or 1.0
    return (-dy / length, dx / length), length


def _quad(p0: Point, control: Point, p1: Point, t: float) -> Point:
    """二次贝塞尔在 t 处的点。"""
    mt = 1.0 - t
    return (
        mt * mt * p0[0] + 2 * mt * t * control[0] + t * t * p1[0],
        mt * mt * p0[1] + 2 * mt * t * control[1] + t * t * p1[1],
    )


def _sample(p0: Point, control: Point, p1: Point, step: float = DRAW_STEP) -> list[Point]:
    """按弧长近似取样（步长 <= step）。"""
    span = math.hypot(p1[0] - p0[0], p1[1] - p0[1]) + 2.0 * math.hypot(
        control[0] - p0[0], control[1] - p0[1])
    count = max(8, int(math.ceil(span / step)))
    return [_quad(p0, control, p1, index / count) for index in range(count + 1)]


def _resample(points: list[Point], step: float = DRAW_STEP) -> list[Point]:
    """把折线按 <= step 的间距加密（直线段）。"""
    if len(points) < 2:
        return list(points)
    out = [points[0]]
    for index in range(1, len(points)):
        a, b = points[index - 1], points[index]
        length = math.hypot(b[0] - a[0], b[1] - a[1])
        count = max(1, int(math.ceil(length / step)))
        for part in range(1, count + 1):
            t = part / count
            out.append((a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t))
    return out


def _blocked(points: list[Point], rects: list[Rect], anchors: tuple[Point, Point], tol: float = TOLERANCE) -> bool:
    """采样点是否进入任一矩形（锚点 4px 内豁免）。"""
    if not points:
        return False
    xs, ys = zip(*points)
    left, right, top, bottom = min(xs), max(xs), min(ys), max(ys)
    ax, ay = anchors[0]
    bx, by = anchors[1]
    radius_sq = tol * tol
    for x, y, w, h in rects:
        l, r, t, b = x + tol, x + w - tol, y + tol, y + h - tol
        if r <= left or l >= right or b <= top or t >= bottom:
            continue
        for px, py in points:
            if (l < px < r and t < py < b and (px - ax)**2 + (py - ay)**2 > radius_sq
                    and (px - bx)**2 + (py - by)**2 > radius_sq):
                return True
    return False


def _lane_paths(src: Rect, src_side: str, dst: Rect, dst_side: str, margin: int, scale: float) -> list[list[tuple[int, int]]]:
    """外侧 lane 候选（scale 越大离得越远）：障碍比默认 lane 更宽时的兜底。"""
    start = edge_router.side_mid(src, src_side)
    end = edge_router.side_mid(dst, dst_side)
    start_stub = edge_router._stub(start, src_side, margin)  # noqa: SLF001
    end_stub = edge_router._stub(end, dst_side, margin)  # noqa: SLF001
    left = int(min(src[0], dst[0]) - margin * scale)
    right = int(max(src[0] + src[2], dst[0] + dst[2]) + margin * scale)
    top = int(min(src[1], dst[1]) - margin * scale)
    bottom = int(max(src[1] + src[3], dst[1] + dst[3]) + margin * scale)
    paths = []
    for lane_x in (left, right):
        paths.append([start, start_stub, (lane_x, start_stub[1]), (lane_x, end_stub[1]), end_stub, end])
    for lane_y in (top, bottom):
        paths.append([start, start_stub, (start_stub[0], lane_y), (end_stub[0], lane_y), end_stub, end])
    return [edge_router._drop_collinear(edge_router._dedupe(path)) for path in paths]  # noqa: SLF001


def _round_corners(points: list[Point], radius: float = 16.0, *, fixed: frozenset[Point] = frozenset()) -> list[Point]:
    """把折线的 90° 拐角换成二次圆角（兜底路径用）。"""
    if len(points) < 3:
        return list(points)
    out: list[Point] = [points[0]]
    for index in range(1, len(points) - 1):
        prev, corner, nxt = points[index - 1], points[index], points[index + 1]
        if corner in fixed:
            out.append(corner)
            continue
        v1 = (corner[0] - prev[0], corner[1] - prev[1])
        v2 = (nxt[0] - corner[0], nxt[1] - corner[1])
        l1 = math.hypot(*v1) or 1.0
        l2 = math.hypot(*v2) or 1.0
        cut = min(radius, l1 / 2.0, l2 / 2.0)
        start = (corner[0] - v1[0] / l1 * cut, corner[1] - v1[1] / l1 * cut)
        end = (corner[0] + v2[0] / l2 * cut, corner[1] + v2[1] / l2 * cut)
        out.append(start)
        for t in (0.25, 0.5, 0.75):
            out.append(_quad(start, corner, end, t))
        out.append(end)
    out.append(points[-1])
    return out


def _as_int(points: list[Point]) -> list[tuple[int, int]]:
    """取整（mask/绘制都用整点）。"""
    return [(int(round(x)), int(round(y))) for x, y in points]


def rounded_polyline(points: list[Point], *, fixed: frozenset[Point]) -> list[tuple[int, int]]:
    """圆角化预览中的自动折点，保留手动拐点并按绘制密度采样。"""
    return _as_int(_resample(_round_corners(points, fixed=fixed)))


def curve(
    src_rect: Rect,
    src_side: str,
    dst_rect: Rect,
    dst_side: str,
    obstacles: list[Rect] | tuple[Rect, ...] = (),
    *,
    margin: int = edge_router.DEFAULT_MARGIN,
) -> dict:
    """
    算一条边的弯线（二次贝塞尔），并保证不进入任何笔记矩形。

    返回：
        {"points": [(x,y)...], "kind": "bezier|rounded-lane|lane|blocked",
         "offset": float, "tried": [...], "blocked": bool}
    """
    start = edge_router.side_mid(src_rect, src_side)
    end = edge_router.side_mid(dst_rect, dst_side)
    anchors = (start, end)
    rects: list[Rect] = [src_rect, dst_rect] + [tuple(rect) for rect in obstacles]
    normal, length = _normal(start, end)
    if length < 2.0:
        return {"points": _as_int([start, end]), "kind": "degenerate", "offset": 0.0, "tried": [], "blocked": False}
    mid = ((start[0] + end[0]) / 2.0, (start[1] + end[1]) / 2.0)
    base = min(MAX_OFFSET, 0.18 * length)
    tried: list[dict] = []
    last_points: list[Point] = []
    for factor, sign in ((1.0, 1.0), (1.0, -1.0), (1.6, 1.0), (1.6, -1.0), (2.2, 1.0), (2.2, -1.0)):
        offset = base * factor * sign
        control = (mid[0] + normal[0] * offset, mid[1] + normal[1] * offset)
        points = _sample(start, control, end)
        blocked = _blocked(points, rects, anchors)
        tried.append({"offset": round(offset, 1), "blocked": blocked})
        last_points = points
        if not blocked:
            return {"points": _as_int(points), "kind": "bezier", "offset": round(offset, 1),
                    "tried": tried, "blocked": False}
    # 兜底：外侧 lane（正交）+ 圆角化；默认 lane 被挡就逐步往外扩（最小绕行优先）
    best = _shortest_lane(src_rect, src_side, dst_rect, dst_side, margin, rects, anchors)
    if best is not None:
        rounded = _round_corners(best)
        sampled = _resample(rounded)
        if _blocked(sampled, rects, anchors):
            sampled = _resample(best)
            kind = "lane"
        else:
            kind = "rounded-lane"
        return {"points": _as_int(sampled), "kind": kind, "offset": 0.0, "tried": tried, "blocked": False}
    return {"points": _as_int(last_points), "kind": "blocked", "offset": 0.0, "tried": tried, "blocked": True}


def _shortest_lane(src_rect, src_side, dst_rect, dst_side, margin, rects, anchors):
    candidates = list(edge_router._candidates(src_rect, src_side, dst_rect, dst_side, margin))  # noqa: SLF001
    for scale in (4.0, 8.0):
        candidates.extend(_lane_paths(src_rect, src_side, dst_rect, dst_side, margin, scale))
    best: list[Point] | None = None
    for candidate in candidates:
        poly = edge_router._drop_collinear(edge_router._dedupe(candidate))  # noqa: SLF001
        if not edge_router._path_valid(poly, src_rect, dst_rect):  # noqa: SLF001
            continue
        sampled = _resample([(float(x), float(y)) for x, y in poly])
        if _blocked(sampled, rects, anchors):
            continue
        if best is None or edge_router.total_length(poly) < edge_router.total_length(best):
            best = [(float(x), float(y)) for x, y in poly]
    return best
