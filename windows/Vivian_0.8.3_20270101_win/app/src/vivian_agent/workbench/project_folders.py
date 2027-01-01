"""Organize notes with workspace-relative folders while keeping stable note IDs."""

import os
from pathlib import Path
import re

from vivian_agent.workbench.transactions import atomic_action
from vivian_agent.shared.errors import WorkbenchError
from vivian_agent.workbench import contract, files


def directory(workspace: Path, value: str) -> Path:
    if not isinstance(value, str):
        raise files.FilesError("请选择工作区内的相对路径")
    path = files._resolve(workspace, value)
    if not path.is_dir():
        raise files.FilesError("项目文件夹不存在")
    return path


def new_directory(workspace: Path, parent: str, name: str, *, existing: Path | None = None) -> Path:
    base = directory(workspace, parent)
    name = name.strip() if isinstance(name, str) else ""
    if (not name or len(name) > 120 or name.startswith(".") or name.endswith(".")
            or files._internal(base, name) or (os.name == "nt" and os.path.isreserved(name))
            or name.lower() in files.DENY_NAMES or re.search(r'[<>:"/\\|?*\x00-\x1f]', name)
            or re.fullmatch(r"(?:CON|PRN|AUX|NUL|COM[1-9¹²³]|LPT[1-9¹²³])(?:\..*)?", name, re.I)):
        raise files.FilesError("名称无效或已由工作台保留，请换一个名称")
    target = base / name
    if (target != existing and os.path.lexists(target)) or target.is_symlink() or target.is_junction():
        raise FileExistsError
    for child in base.iterdir():
        if child == existing:
            continue
        if child.name.startswith(".") or child.is_symlink() or child.is_junction() or not child.is_dir():
            continue
        if (files.project_title(child) or "").casefold() == name.casefold():
            raise FileExistsError
    return target


def create_folder(workspace: Path, payload: dict) -> dict:
    try:
        target = new_directory(workspace, payload.get("parent", ""), payload.get("name", ""))
        target.mkdir()
    except FileExistsError:
        return {"ok": False, "error": "该位置已有同名文件或文件夹"}
    except OSError:
        return {"ok": False, "error": "无法创建文件夹，请检查位置和写入权限"}
    except WorkbenchError as error:
        return {"ok": False, "error": str(error)}
    return {"ok": True, "path": target.relative_to(workspace).as_posix()}


def note_folder(workspace: Path, value: str) -> str:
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
