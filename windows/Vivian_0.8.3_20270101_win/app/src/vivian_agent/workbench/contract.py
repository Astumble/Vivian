"""
工作台契约：笔记（note）/ 箭头（edge）/ 方框（zone）三种对象的字段、上限与能力档位。

所属层：领域层（workbench）。
上游调用者：notes.py / edges.py / zones.py / graph.py / flows.py / api.py。
下游依赖：vivian_agent.shared.errors（WorkbenchError）。

为什么把契约单独成文件（M7 §4 数据契约）：
  前端、HTTP 层、存储层必须对「字段名 / 合法取值 / 上限」有同一份理解；
  散落三处就一定会漂移（M6 报告 §5「行数当场量」的同类教训）。
  这里同时定义能力档位（R1.3）：颜色只是外衣，档位才是契约。
"""

from __future__ import annotations

import re
import time
import uuid
from typing import Any

from vivian_agent.shared.errors import WorkbenchError

# ---------- 上限（R2 / R4.3） ----------
MAX_NOTES = 30
DEFAULT_MAX_HOPS = 8
DEFAULT_ZONE_ID = "zone-default"

# ---------- 能力档位（R1.3：档位是契约，颜色由 UI 外显） ----------
CAPABILITIES = ("readonly", "workspace", "machine", "danger")
CAPABILITY_RANK = {"readonly": 0, "workspace": 1, "machine": 2, "danger": 3}
CAPABILITY_LABEL = {"readonly": "只读", "workspace": "工作区", "machine": "整机", "danger": "危险"}
CAPABILITY_COLOR = {"readonly": "#1a7f37", "workspace": "#9a6700", "machine": "#cf222e", "danger": "#1f2328"}

# 动作 → 所需最低档位。read 之外的动作都由服务端重新校验（R1.4）。
ACTION_RANK = {"read": 0, "write_note": 1, "flow_turn": 1, "write_path": 1, "exec": 3}

# ---------- 箭头 ----------
EDGE_MODES = ("auto", "manual")
EDGE_DIRECTIONS = ("one", "both")
# C2'：手动连线从笔记四边连接点拖出；side 只是视觉锚点，不参与权限/执行语义。
EDGE_SIDES = ("top", "right", "bottom", "left")
# 连线显隐三态（P0-A）：normal 可被笔记盖住 / pinned 永远置顶 / hidden 不画。
EDGE_LAYERS = ("normal", "pinned", "hidden")

# C6：笔记颜色只是 UI 标记（不是 D2 的权限色；权限色由 zone.capability 决定）。
NOTE_COLORS = ("", "blue", "green", "amber", "purple", "red", "gray")

# ---------- 页签 ----------
TABS = ("task", "context", "log")
TAB_FILES = {"task": "task.md", "context": "context.md", "log": "log.md"}

# ---------- 显隐三档 ----------
VISIBILITIES = ("pinned", "normal", "hidden")

# ---------- 笔记种类（M8 D3：文件夹工作区节点） ----------
NOTE_KINDS = ("note", "workspace", "chat", "script", "hive", "tasks", "discussion")

# 笔记 id 只允许小写字母/数字/连字符：它同时是目录名，必须防路径穿越。
_NOTE_ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]{2,63}$")
_ZONE_ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]{2,63}$")


def utc_now() -> str:
    """当前 UTC 时间串（ISO 8601，带毫秒，所有 meta 的 createdAt/updatedAt 都用它）。"""
    return time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime()) + "Z"


def new_note_id() -> str:
    """生成一个新的笔记 id（形如 n-20261017-a1b2c3d4）。

    为什么要带时间前缀：node 目录用 id 命名，人翻目录时按时间排序即可读；
    后缀用 uuid 片段避免同一秒内创建两个笔记撞号。
    """
    return "n-" + time.strftime("%Y%m%d-%H%M%S", time.gmtime()) + "-" + uuid.uuid4().hex[:8]


def new_zone_id() -> str:
    """生成一个新的方框 id（形如 z-20261017-ab12cd34）。"""
    return "z-" + time.strftime("%Y%m%d-%H%M%S", time.gmtime()) + "-" + uuid.uuid4().hex[:8]


def valid_note_id(note_id: str) -> bool:
    """笔记 id 是否合法（正则同时挡掉 ../ 之类的路径穿越）。"""
    return bool(_NOTE_ID_RE.match(note_id or ""))


def valid_zone_id(zone_id: str) -> bool:
    """方框 id 是否合法。"""
    return bool(_ZONE_ID_RE.match(zone_id or ""))


def clamp_int(value: Any, low: int, high: int, default: int) -> int:
    """把任意输入夹到 [low, high]；非整数返回 default（UI 传脏数据不许弄坏布局）。"""
    try:
        number = int(value)
    except (TypeError, ValueError):
        return default
    return max(low, min(high, number))


def default_layout(index: int = 0) -> dict[str, int]:
    """新笔记的默认位置：按序号斜着排，避免全部叠在同一点（R4：窗口内浮层）。"""
    return {"x": 24 + (index % 6) * 28, "y": 24 + (index % 6) * 22, "w": 320, "h": 260, "z": index + 1}


def normalize_layout(raw: dict[str, Any] | None) -> dict[str, int]:
    """校验并夹紧布局（x/y 不许为负，w/h/z 有上下限）。"""
    raw = raw or {}
    return {
        "x": clamp_int(raw.get("x"), 0, 20000, 24),
        "y": clamp_int(raw.get("y"), 0, 20000, 24),
        "w": clamp_int(raw.get("w"), 240, 1200, 320),
        "h": clamp_int(raw.get("h"), 180, 900, 260),
        "z": clamp_int(raw.get("z"), 1, 999, 1),
    }


def visibility_of(meta: dict[str, Any]) -> str:
    """把 pinned/hidden 两个布尔映射成三档显隐（hidden 优先，避免两真并存）。"""
    if meta.get("hidden"):
        return "hidden"
    if meta.get("pinned"):
        return "pinned"
    return "normal"


def normalize_meta(raw: dict[str, Any], note_id: str) -> dict[str, Any]:
    """把磁盘上的 meta.json 补齐成完整契约（旧字段/缺字段都不许让前端崩）。"""
    raw = dict(raw or {})
    title = str(raw.get("title") or "未命名笔记").strip()[:200] or "未命名笔记"
    visibility = str(raw.get("visibility") or visibility_of(raw))
    if visibility not in VISIBILITIES:
        visibility = "normal"
    kind = str(raw.get("kind") or "note")
    if kind not in NOTE_KINDS:
        kind = "note"
    color = str(raw.get("color") or "")
    if color not in NOTE_COLORS:
        color = ""
    return {
        "id": note_id,
        "title": title,
        "kind": kind,
        "agent_area": str(raw.get("agent_area") or ""),
        "folder": str(raw.get("folder") or ""),
        "model": str(raw.get("model") or ""),
        "provider": str(raw.get("provider") or ""),
        "color": color,
        "zone_id": str(raw.get("zone_id") or DEFAULT_ZONE_ID),
        "pinned": visibility == "pinned",
        "hidden": visibility == "hidden",
        "layout": normalize_layout(raw.get("layout")),
        "createdAt": str(raw.get("createdAt") or utc_now()),
        "updatedAt": str(raw.get("updatedAt") or utc_now()),
    }


def default_meta(
    note_id: str,
    *,
    title: str,
    layout: dict[str, Any] | None,
    zone_id: str = DEFAULT_ZONE_ID,
    kind: str = "note",
    folder: str = "",
) -> dict[str, Any]:
    """新笔记的 meta.json 内容（字段与 §4 数据契约一一对应）。"""
    now = utc_now()
    return {
        "id": note_id,
        "title": str(title or "未命名笔记").strip()[:200] or "未命名笔记",
        "kind": kind if kind in NOTE_KINDS else "note",
        "agent_area": "",
        "folder": str(folder or ""),
        "model": "",
        "provider": "",
        "color": "",
        "zone_id": zone_id if valid_zone_id(zone_id or "") else DEFAULT_ZONE_ID,
        "pinned": False,
        "hidden": False,
        "layout": normalize_layout(layout),
        "createdAt": now,
        "updatedAt": now,
    }


def default_tabs(title: str) -> dict[str, str]:
    """三份 md 的初始内容（md 是唯一真相，所以创建时就落成真实文件）。"""
    return {
        "task": f"# {title}\n\n<!-- 这个笔记要做什么？写在这里；保存后写回本文件（md 是唯一真相）。 -->\n",
        "context": "# 上下文\n\n<!-- 会被上游箭头喂进来的内容、以及需要模型知道的背景。 -->\n",
        "log": "# 操作日志（只追加）\n\n",
    }


def normalize_edge(raw: dict[str, Any], note_ids: set[str]) -> dict[str, Any]:
    """校验一条箭头；不合法抛 WorkbenchError（HTTP 层转成 ok:false）。"""
    source = str(raw.get("from") or "")
    target = str(raw.get("to") or "")
    if source not in note_ids or target not in note_ids:
        raise WorkbenchError(f"箭头端点必须是已存在的笔记：{source} -> {target}")
    if source == target and raw.get("canvas") is not True:
        raise WorkbenchError("箭头不能指向自己（自环）")
    mode = str(raw.get("mode") or "manual")
    if mode not in EDGE_MODES:
        raise WorkbenchError(f"mode 必须是 {EDGE_MODES} 之一")
    direction = str(raw.get("direction") or "one")
    if direction not in EDGE_DIRECTIONS:
        raise WorkbenchError(f"direction 必须是 {EDGE_DIRECTIONS} 之一")
    from_side = str(raw.get("fromSide") or "")
    to_side = str(raw.get("toSide") or "")
    for label, side in (("fromSide", from_side), ("toSide", to_side)):
        if side and side not in EDGE_SIDES:
            raise WorkbenchError(f"{label} 必须是 {EDGE_SIDES} 之一或留空：{side}")
    layer = str(raw.get("layer") or "")
    if layer and layer not in EDGE_LAYERS:
        raise WorkbenchError(f"layer 必须是 {EDGE_LAYERS} 之一：{layer}")
    if not layer:
        # 旧客户端只传 hidden=true/false；迁移成 layer（hidden 继续镜像，兼容旧 UI）。
        layer = "hidden" if raw.get("hidden") else "normal"
    return {
        "id": f"{source}->{target}",
        "from": source,
        "to": target,
        "mode": mode,
        "direction": direction,
        "layer": layer,
        "hidden": layer == "hidden",
        "maxHops": clamp_int(raw.get("maxHops"), 1, DEFAULT_MAX_HOPS, DEFAULT_MAX_HOPS),
        # 连接点锚点（空 = 由 UI 按两个笔记的相对位置自动选边）
        "fromSide": from_side,
        "toSide": to_side,
    }


def normalize_zone(raw: dict[str, Any], zone_id: str) -> dict[str, Any]:
    """校验并补齐一个方框（capability 非法一律降为 readonly —— fail-closed）。"""
    capability = str(raw.get("capability") or "readonly")
    if capability not in CAPABILITIES:
        capability = "readonly"
    paths = raw.get("paths")
    if not isinstance(paths, list):
        paths = ["."]
    cleaned_paths = [str(item) for item in paths if str(item).strip()] or ["."]
    members = raw.get("members") if isinstance(raw.get("members"), list) else []
    now = utc_now()
    return {
        "id": zone_id,
        "name": str(raw.get("name") or "未命名方框").strip()[:80] or "未命名方框",
        "color": str(raw.get("color") or CAPABILITY_COLOR[capability]),
        "capability": capability,
        "paths": cleaned_paths,
        "members": [str(item) for item in members],
        "parent": None,  # §8 未确认 5：嵌套留 M8，当前扁平
        "createdAt": str(raw.get("createdAt") or now),
        "updatedAt": str(raw.get("updatedAt") or now),
    }
