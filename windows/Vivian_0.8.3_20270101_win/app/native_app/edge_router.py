"""
edge_router：笔记连线的直角路由（电路板风格），纯函数、不依赖 Qt。

所属层：桌面外壳（native_app）。
上游调用者：native_app/connections.py（每次 relayout 重算路径）。
下游依赖：无（只用 Python 标准库，方便单测）。

为什么单独成文件：
    路由是纯几何问题，和窗口/绘制无关。抽成无 Qt 依赖的函数后，
    tests_ours/test_edge_router.py 可以在没有 QApplication 的情况下验证
    上/下/左/右/右下/同轴/重叠/零距离等边界，避免"靠肉眼调线"。

设计要点：
    · 只允许水平/垂直线段与 90° 拐角（Z 形 / L 形）；
    · 先从源边垂直出 margin、再从目标边垂直进 margin（两段"引脚"）；
    · 显式 fromSide/toSide 优先；缺省时按阅读顺序选边：
      目标在下方 → bottom→top；目标在右方 → right→left；右下同时成立优先纵向；
    · 候选路径若穿过两端矩形内部则换另一种拐角；仍不行就绕到包围盒外侧的通道；
    · 两轴重叠时优先换到"两端锚点都在对方矩形外"的边（resolve_sides）；四条边中点
      全部落在对方矩形内（包含/完全重叠）才允许内部锚点，并由调用方记录已知限制；
    · 输出点列已去掉重复点与共线中间点，方便直接画折线/做 mask。
"""

from __future__ import annotations

from typing import Iterable

# 一个矩形用 (x, y, w, h) 整数四元组表示，坐标是屏幕全局坐标（逻辑像素）。
Rect = tuple[int, int, int, int]
Point = tuple[int, int]

SIDES = ("top", "right", "bottom", "left")
# 每条边的"向外"单位方向：top 向外是 y-1，right 向外是 x+1，以此类推。
OUTWARD = {"top": (0, -1), "right": (1, 0), "bottom": (0, 1), "left": (-1, 0)}
DEFAULT_MARGIN = 18


def _num(value: float) -> int:
    """四舍五入到整数像素（路由结果必须是整点，mask/绘制都按整点算）。"""
    return int(round(value))


def center(rect: Rect) -> Point:
    """矩形中心点。"""
    x, y, w, h = rect
    return (_num(x + w / 2.0), _num(y + h / 2.0))


def side_mid(rect: Rect, side: str) -> Point:
    """某一侧的中点（线路在窗口上的锚点）。"""
    x, y, w, h = rect
    if side == "top":
        return (_num(x + w / 2.0), y)
    if side == "bottom":
        return (_num(x + w / 2.0), y + h)
    if side == "left":
        return (x, _num(y + h / 2.0))
    if side == "right":
        return (x + w, _num(y + h / 2.0))
    raise ValueError("非法边: " + str(side))


def _overlap(a_start: int, a_len: int, b_start: int, b_len: int) -> bool:
    """一维区间是否相交（含 0 间距：窗口边缘贴边也算重叠）。"""
    return a_start <= b_start + b_len and b_start <= a_start + a_len


def choose_sides(src: Rect, dst: Rect) -> tuple[str, str]:
    """
    没有显式 fromSide/toSide 时，按相对位置选一对互相面对的边。

    规则（与产品需求 #5 + 追加要求 C 一致）：
        两矩形在 x 轴投影重叠（含 0 间距）→ 纵向优先（目标在下 bottom→top，否则 top→bottom）
        两矩形在 y 轴投影重叠（x 不重叠）→ 横向（目标在右 right→left，否则 left→right）
        两轴都重叠 → 取中心偏移较大的那一轴
        x/y 都不重叠 → 阅读顺序：下 > 右 > 上 > 左
    这样 T1/T2 水平重叠时不会“从右边出去绕到左边”，而是直接上下连接。

    参数：
        src: 源笔记窗口矩形 (x, y, w, h)。
        dst: 目标笔记窗口矩形 (x, y, w, h)。

    返回：
        (源边, 目标边)，例如 ("bottom", "top")。
    """
    scx, scy = center(src)
    dcx, dcy = center(dst)
    x_overlap = _overlap(src[0], src[2], dst[0], dst[2])
    y_overlap = _overlap(src[1], src[3], dst[1], dst[3])
    if x_overlap and not y_overlap:
        return ("bottom", "top") if dcy > scy else ("top", "bottom")
    if y_overlap and not x_overlap:
        return ("right", "left") if dcx > scx else ("left", "right")
    if x_overlap and y_overlap:
        if abs(dcy - scy) >= abs(dcx - scx):
            return ("bottom", "top") if dcy >= scy else ("top", "bottom")
        return ("right", "left") if dcx >= scx else ("left", "right")
    if dcy > scy:
        return ("bottom", "top")
    if dcx > scx:
        return ("right", "left")
    if dcy < scy:
        return ("top", "bottom")
    return ("left", "right")


def _inside(point: Point, rect: Rect) -> bool:
    """点是否严格落在矩形内部（贴边不算：锚点贴边仍能走线）。"""
    x, y, w, h = rect
    return x < point[0] < x + w and y < point[1] < y + h


def side_inside(rect: Rect, side: str, other: Rect) -> bool:
    """rect 某条边的中点是否落在 other 矩形内部（F3 的换边判据）。"""
    return _inside(side_mid(rect, side), other)


def anchors_degenerate(src: Rect, src_side: str, dst: Rect, dst_side: str) -> bool:
    """两端锚点是否至少有一个落在对方矩形内部。"""
    return side_inside(src, src_side, dst) or side_inside(dst, dst_side, src)


def _side_pairs(src: Rect, dst: Rect, base: tuple[str, str]) -> list[tuple[str, str]]:
    """候选边对：base 优先，其余四对按两端锚点曼哈顿距离从近到远。"""

    def distance(pair: tuple[str, str]) -> int:
        a, b = side_mid(src, pair[0]), side_mid(dst, pair[1])
        return abs(a[0] - b[0]) + abs(a[1] - b[1])

    others = [pair for pair in (("bottom", "top"), ("top", "bottom"), ("right", "left"), ("left", "right")) if pair != base]
    return [base] + sorted(others, key=distance)


def resolve_sides(src: Rect, src_side: str, dst: Rect, dst_side: str) -> tuple[str, str, bool]:
    """
    决定实际使用的两端边，并标注是否退化为"锚点落在对方矩形内部"。

    规则（M13 阶段 1 F3，已裁决）：
        1. 显式 fromSide/toSide 优先（数据里写了就用它，不偷偷改写）；
        2. 自动选边从 choose_sides 的相对位置规则出发；若这一对锚点落在对方矩形内部，
           换一对"两端锚点都在对方矩形外"的边（多对可用时取锚点距离最短的），
           这样路径仍然不进入两端矩形；
        3. 四条边中点全部落在对方矩形内（包含/完全重叠，几何上不可避免）时，
           允许锚点落在对方内部并返回 degenerate=True：调用方要写 route-degenerate
           日志，报告里记为已知限制（不是悄悄放过）；
        4. 显式边自身退化时同样返回 degenerate=True（用户选的就是内部锚点）。

    返回：
        (源边, 目标边, 是否退化)
    """
    if src_side in SIDES and dst_side in SIDES:
        return src_side, dst_side, anchors_degenerate(src, src_side, dst, dst_side)
    base = choose_sides(src, dst)
    for pair in _side_pairs(src, dst, base):
        candidate = (
            src_side if src_side in SIDES else pair[0],
            dst_side if dst_side in SIDES else pair[1],
        )
        if not anchors_degenerate(src, candidate[0], dst, candidate[1]):
            return candidate[0], candidate[1], False
    fallback = (
        src_side if src_side in SIDES else base[0],
        dst_side if dst_side in SIDES else base[1],
    )
    return fallback[0], fallback[1], True


def _stub(point: Point, side: str, margin: int) -> Point:
    """从锚点沿该边向外走 margin（引脚起点/终点）。"""
    dx, dy = OUTWARD[side]
    return (point[0] + dx * margin, point[1] + dy * margin)


def _dedupe(points: Iterable[Point]) -> list[Point]:
    """去掉连续重复点。"""
    result: list[Point] = []
    for point in points:
        if not result or result[-1] != point:
            result.append(point)
    return result


def _drop_collinear(points: list[Point]) -> list[Point]:
    """去掉共线的中间点（三点点同 x 或同 y 时中间点不贡献拐角）。"""
    if len(points) <= 2:
        return points
    result = [points[0]]
    for index in range(1, len(points) - 1):
        prev_point, point, next_point = result[-1], points[index], points[index + 1]
        same_x = prev_point[0] == point[0] == next_point[0]
        same_y = prev_point[1] == point[1] == next_point[1]
        # 只有"点落在前后两点的线段之间"才能删；否则会把回折（如锚点被折回）
        # 抹平，导致路径实际不再经过锚点/端点。
        between_x = min(prev_point[0], next_point[0]) <= point[0] <= max(prev_point[0], next_point[0])
        between_y = min(prev_point[1], next_point[1]) <= point[1] <= max(prev_point[1], next_point[1])
        if (same_x and between_y) or (same_y and between_x):
            continue
        result.append(point)
    result.append(points[-1])
    return result


def _segment_hits_rect(a: Point, b: Point, rect: Rect, pad: float = 1.0) -> bool:
    """
    轴对齐线段是否穿过矩形**内部**（贴边不算；pad 让贴边有 1px 容差）。

    只处理水平/垂直线段；出现斜线直接视为穿矩形（路由 bug，测试会抓到）。
    """
    x, y, w, h = rect
    left, top = x + pad, y + pad
    right, bottom = x + w - pad, y + h - pad
    if left >= right or top >= bottom:
        return False
    if a[1] == b[1]:  # 水平
        yy = a[1]
        if not (top < yy < bottom):
            return False
        low, high = sorted((a[0], b[0]))
        return high > left and low < right
    if a[0] == b[0]:  # 垂直
        xx = a[0]
        if not (left < xx < right):
            return False
        low, high = sorted((a[1], b[1]))
        return high > top and low < bottom
    return True


def _is_orthogonal(points: list[Point]) -> bool:
    """点列是否只有水平/垂直线段。"""
    for index in range(1, len(points)):
        ax, ay = points[index - 1]
        bx, by = points[index]
        if ax != bx and ay != by:
            return False
    return True


def _path_valid(points: list[Point], src: Rect, dst: Rect) -> bool:
    """路径是否只含正交段、且不穿过两端矩形内部。"""
    if not _is_orthogonal(points):
        return False
    for index in range(1, len(points)):
        a, b = points[index - 1], points[index]
        if _segment_hits_rect(a, b, src) or _segment_hits_rect(a, b, dst):
            return False
    return True


def _length(points: list[Point]) -> int:
    """曼哈顿总长度（正交路径的长度）。"""
    total = 0
    for index in range(1, len(points)):
        ax, ay = points[index - 1]
        bx, by = points[index]
        total += abs(bx - ax) + abs(by - ay)
    return total


def _candidates(src: Rect, src_side: str, dst: Rect, dst_side: str, margin: int) -> list[list[Point]]:
    """候选路径：先试两种 L 拐角，再试外侧通道绕行。"""
    s = side_mid(src, src_side)
    t = side_mid(dst, dst_side)
    s2 = _stub(s, src_side, margin)
    t2 = _stub(t, dst_side, margin)
    candidates = [
        [s, s2, (t2[0], s2[1]), t2, t],  # 先水平后垂直
        [s, s2, (s2[0], t2[1]), t2, t],  # 先垂直后水平
    ]
    # 外侧通道：左右各一条竖 lane + 上下各一条横 lane（4 个候选）。
    # 用于"重叠窗口/会穿矩形"时的最小绕行：先出 margin→沿外侧走→再进入，
    # 拐角数 4；哪个方向更短由 _length 决定（测试约束 ≤ bbox 周长 + margin*4）。
    left_edge = min(src[0], dst[0]) - margin * 2
    right_edge = max(src[0] + src[2], dst[0] + dst[2]) + margin * 2
    top_edge = min(src[1], dst[1]) - margin * 2
    bottom_edge = max(src[1] + src[3], dst[1] + dst[3]) + margin * 2
    for lane_x in (left_edge, right_edge):
        candidates.append([s, s2, (lane_x, s2[1]), (lane_x, t2[1]), t2, t])
    for lane_y in (top_edge, bottom_edge):
        candidates.append([s, s2, (s2[0], lane_y), (t2[0], lane_y), t2, t])
    return [_drop_collinear(_dedupe(candidate)) for candidate in candidates]


def route(
    src_rect: Rect,
    src_side: str,
    dst_rect: Rect,
    dst_side: str,
    margin: int = DEFAULT_MARGIN,
) -> list[Point]:
    """
    计算一条边的直角路径（屏幕全局逻辑坐标）。

    参数：
        src_rect: 源笔记窗口矩形 (x, y, w, h)。
        src_side: 源边 "top"/"right"/"bottom"/"left"；空串表示自动选。
        dst_rect: 目标笔记窗口矩形 (x, y, w, h)。
        dst_side: 目标边；空串表示自动选。
        margin: 引脚长度（默认 18px）。

    返回：
        整点列表 [(x, y), ...]，首点=源锚点、末点=目标锚点，只含正交线段。

    异常：
        ValueError: 边长参数非法。
    """
    src_side, dst_side, _degenerate = resolve_sides(src_rect, src_side, dst_rect, dst_side)
    margin = max(1, int(margin))
    if side_mid(src_rect, src_side) == side_mid(dst_rect, dst_side):
        # 两端锚点重合（贴边/零距离）：零长度路径，天然不穿过任何矩形内部。
        return [side_mid(src_rect, src_side)]
    candidates = _candidates(src_rect, src_side, dst_rect, dst_side, margin)
    valid = [candidate for candidate in candidates if _path_valid(candidate, src_rect, dst_rect)]
    if valid:
        return min(valid, key=_length)
    # 重叠/贴边等极端几何：优先返回外侧通道（最不容易压住正文），
    # 但仍保证正交与端点正确；测试对"重叠"只断言正交/端点/不穿内部。
    lanes = [candidate for candidate in candidates[2:] if candidate]
    return lanes[0] if lanes else candidates[0]


def route_to_point(src_rect: Rect, src_side: str, point: Point, margin: int = DEFAULT_MARGIN) -> list[Point]:
    """
    拖拽预览专用：从源锚点出发，正交地连到当前鼠标点。

    规则：先从源边垂直出 margin，再水平/垂直一步到鼠标点；不做矩形避让
    （鼠标点本身没有矩形，预览只需要"跟手、不花哨"）。

    返回：
        整点列表，首点=源锚点，末点=鼠标点。
    """
    if src_side not in SIDES:
        raise ValueError("非法边: " + str(src_side))
    margin = max(1, int(margin))
    start = side_mid(src_rect, src_side)
    stub = _stub(start, src_side, margin)
    if src_side in ("left", "right"):
        points = [start, stub, (point[0], stub[1]), point]
    else:
        points = [start, stub, (stub[0], point[1]), point]
    return _drop_collinear(_dedupe(points))


def route_through(
    src_rect: Rect,
    src_side: str,
    anchors: list[Point],
    cursor: Point,
    margin: int = DEFAULT_MARGIN,
) -> list[Point]:
    """
    边画边布线（EDA click-click）用的预览路径：起点 → 已放锚点 → 当前光标。

    锚点是用户单击空白桌面放下的 90° 拐点；这里每个锚点/光标点都用
    "先水平后垂直" 的 L 段连接，保证预览线始终正交（拐角朝用户点击位置收敛）。
    """
    if src_side not in SIDES:
        raise ValueError("非法边: " + str(src_side))
    margin = max(1, int(margin))
    points: list[Point] = [side_mid(src_rect, src_side), _stub(side_mid(src_rect, src_side), src_side, margin)]
    for target in list(anchors) + [cursor]:
        target_point = (int(target[0]), int(target[1]))
        last = points[-1]
        if last == target_point:
            continue
        if last[0] != target_point[0] and last[1] != target_point[1]:
            points.append((target_point[0], last[1]))
        points.append(target_point)
    return _drop_collinear(_dedupe(points))


def total_length(points: list[Point]) -> int:
    """点列的正交总长度（供 UI/测试统计用）。"""
    return _length(points)
