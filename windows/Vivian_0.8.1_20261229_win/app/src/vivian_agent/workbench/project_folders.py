"""Organize notes with workspace-relative folders while keeping stable note IDs."""

import re

from vivian_agent.workbench.transactions import atomic_action
from vivian_agent.shared.errors import WorkbenchError
from vivian_agent.workbench import contract, files


def directory(workspace, value):
    raw = str(value or "").strip().replace("\\", "/")
    if raw.startswith("/"):
        raise files.FilesError("请选择工作区内的相对路径")
    path = files._resolve(workspace, raw)
    if not path.is_dir():
        raise files.FilesError("项目文件夹不存在")
    return path


def create_folder(workspace, payload):
    name = str(payload.get("name") or "").strip()
    if (not name or len(name) > 120 or name.startswith(".") or name.endswith(".")
            or name.lower() in files.DENY_NAMES or re.search(r'[<>:"/\\|?*\x00-\x1f]', name)
            or re.fullmatch(r"(?:CON|PRN|AUX|NUL|COM[1-9¹²³]|LPT[1-9¹²³])(?:\..*)?", name, re.I)):
        return {"ok": False, "error": "请输入有效的文件夹名称"}
    try:
        target = directory(workspace, payload.get("parent")) / name
        target.mkdir()
    except FileExistsError:
        return {"ok": False, "error": "该位置已有同名文件或文件夹"}
    except (WorkbenchError, OSError) as error:
        return {"ok": False, "error": str(error)}
    return {"ok": True, "path": target.relative_to(workspace).as_posix()}


def note_folder(workspace, value):
    folder = directory(workspace, value).relative_to(workspace).as_posix()
    return "" if folder == "." else folder


@atomic_action
def duplicate_note(workbench, note_id):
    notes = workbench.notes
    with notes.write_lock:
        try:
            source = notes.read(note_id)
            original = source["meta"]
            if original["kind"] != "note":
                return {"ok": False, "error": "只能复制普通笔记"}
            zone = workbench.zones.get(original["zone_id"])
            note = notes.create(
                title=original["title"][:195] + "（副本）", model=original["model"],
                provider=original["provider"], zone_id=zone["id"] if zone else contract.DEFAULT_ZONE_ID,
                folder=original["folder"], color=original["color"],
                initial_tabs={tab: source["tabs"][tab] for tab in ("task", "context")},
            )
            meta = note["meta"]
            try:
                if original["agent_area"]:
                    note = notes.update_meta(meta["id"], {"agent_area": original["agent_area"]})
                workbench.zones.assign(meta["id"], meta["zone_id"], reason="duplicate-note")
            except (WorkbenchError, OSError, ValueError):
                workbench.zones.detach_note(meta["id"])
                notes.delete(meta["id"])
                raise
        except (WorkbenchError, OSError, ValueError) as error:
            return {"ok": False, "error": str(error)}
    return {"ok": True, "note": note}
