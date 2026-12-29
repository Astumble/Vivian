"""Persist workbench layout separately from native edge and note state."""

import re
from threading import Lock
from uuid import uuid4

from vivian_agent.shared.errors import WorkbenchError
from vivian_agent.workbench.records import Records

_LOCK = Lock()
_RESERVED = {"笔记", "流程图", "版本", "技能", "技能审批", "进化", "计划", "探索", "交互"}
_OPTIONAL = {"evolution", "plan", "explore", "plugins", "interaction"}
_SECTION = re.compile(r"section-[a-f0-9]{32}")


def _name(value):
    label = value.strip() if isinstance(value, str) else ""
    if not 1 <= len(label) <= 24 or not label.isprintable() or label in _RESERVED:
        raise WorkbenchError("请使用 1 到 24 个可见字符，并避开内置分区名")
    return label


def _sections(payload):
    items = payload.get("sections", [])
    if not isinstance(items, list):
        raise WorkbenchError("分区列表格式有误")
    result = []
    seen = set()
    for item in items:
        key = item.get("id") if isinstance(item, dict) else None
        if not isinstance(key, str) or not _SECTION.fullmatch(key) or key in seen:
            raise WorkbenchError("分区标识无效")
        seen.add(key)
        result.append({"id": key, "name": _name(item.get("name"))})
    return result


def _change(items, data):
    if set(data) == {"addSection"}:
        name = _name(data["addSection"])
        if name == "插件" or any(row["name"].casefold() == name.casefold() for row in items):
            raise WorkbenchError("分区名称已存在")
        return [*items, {"id": "section-" + uuid4().hex, "name": name}]
    if set(data) == {"removeSection"}:
        remaining = [row for row in items if row["id"] != data["removeSection"]]
        if len(remaining) < len(items):
            return remaining
    raise WorkbenchError("请选择已创建的分区")


WIDTHS = {"rail": (68, 160), "tree": (150, 450), "right": (180, 480)}


def preferences(root, payload=None, records=None):
    path = root / "sidebar-state.json"
    if payload is None:
        try:
            payload = (records or Records(root)).read(path)
        except FileNotFoundError:
            payload = {}
    if not isinstance(payload, dict):
        payload = {}
    settings = {}
    for name, (minimum, maximum) in WIDTHS.items():
        width = payload.get(name)
        if type(width) is int:
            settings[name] = min(maximum, max(minimum, width))
    for side in ("left", "right"):
        key = side + "Closed"
        if isinstance(payload.get(key), bool):
            settings[key] = payload[key]
    hidden = payload.get("hiddenPages")
    if isinstance(hidden, list):
        known = {item for item in hidden if isinstance(item, str) and item in _OPTIONAL}
        if known:
            settings["hiddenPages"] = sorted(known)
    if sections := _sections(payload):
        settings["sections"] = sections
    return settings


def save(root, payload, records=None):
    # Layout snapshots can arrive after a section edit. Only explicit commands edit the list.
    with _LOCK:
        settings = preferences(root, records=records)
        if "hidePage" in payload or "showPage" in payload:
            page = payload.get("hidePage", payload.get("showPage"))
            if len(payload) != 1 or not isinstance(page, str) or page not in _OPTIONAL:
                raise WorkbenchError("请选择可拆卸页面")
            hidden = set(settings.pop("hiddenPages", []))
            if "hidePage" in payload:
                hidden.add(page)
            else:
                hidden.discard(page)
            if hidden:
                settings["hiddenPages"] = sorted(hidden)
        elif "addSection" in payload or "removeSection" in payload:
            items = _change(settings.get("sections", []), payload)
            settings["sections"] = items
        else:
            layout = {k: v for k, v in payload.items() if k not in ("sections", "hiddenPages")}
            settings.update(preferences(root, layout))
        if not settings.get("sections"):
            settings.pop("sections", None)
        (records or Records(root)).write(root / "sidebar-state.json", settings)
        return settings
