"""Rename a visible workspace item without moving a flow's metadata or changing note IDs."""
import json
import os
from pathlib import Path
from uuid import uuid4

from vivian_agent.infrastructure.storage import SQLiteRepository
from vivian_agent.shared.errors import WorkbenchError
from vivian_agent.workbench import files
from vivian_agent.workbench.project_folders import directory, new_directory
from vivian_agent.workbench.transactions import atomic_action


def _display_title(root: Path, relative: str, name: str) -> dict:
    if not 1 <= len(name) <= 80 or any(ord(c) < 32 for c in name):
        raise files.FilesError("请填写 1 至 80 字的流程图名称")
    if relative:
        # The regular file resolver intentionally refuses to enter child projects.
        parent, _, leaf = relative.rpartition("/")
        base = directory(root, parent)
        project = base / leaf
        if (not leaf or leaf.startswith(".") or leaf.endswith((" ", ".")) or ":" in leaf
                or leaf.casefold() in files.DENY_NAMES or files._internal(base, leaf)
                or project.resolve() != project or project.is_symlink() or project.is_junction()
                or not files.project_title(project)):
            raise files.FilesError("只能改名当前工作区中的流程图")
        new_directory(root, parent, name, existing=project)
    else:
        project = root
    marker = project / files.MARK
    if marker.is_symlink() or marker.is_junction() or marker.resolve() != marker:
        raise files.FilesError("无法更改此流程图名称")
    original = None
    if marker.exists():
        if marker.stat().st_nlink != 1:
            raise files.FilesError("不能改写链接文件")
        files.marker(project)
        original = marker.read_bytes()
        data = json.loads(original.decode("utf8"))
    elif project == root:
        data = {"format": "Vivian.flow/1"}
    else:
        raise files.FilesError("找不到流程图")
    data["title"] = name
    content = json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode("utf8")
    if len(content) > 4096:
        raise files.FilesError("名称过长，流程图标记将超过允许大小")
    temporary = project / (".title-" + uuid4().hex + ".tmp")
    with temporary.open("xb") as stream:
        try:
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
        except OSError:
            stream.close()
            temporary.unlink(missing_ok=True)
            raise
    try:
        if original is None:
            temporary.rename(marker)
        elif marker.resolve() == marker and marker.stat().st_nlink == 1 and marker.read_bytes() == original:
            temporary.replace(marker)
        else:
            raise files.FilesError("流程图刚被修改，请刷新后重试")
    finally:
        temporary.unlink(missing_ok=True)
    return dict(ok=True, path=relative, name=name)


@atomic_action
def _update_tree(wb, source, target, moved, changes):
    # File rename on Windows is single-volume and refuses another existing destination.
    for meta, folder in changes:
        wb.notes.update_meta(meta["id"], {"folder": folder})
    source.rename(target)
    moved.append(True)
    return dict(ok=True, path=target.relative_to(wb.workspace).as_posix(), name=target.name)


def _rename(wb, kind, relative, name):
    root = wb.workspace
    if kind == "project":
        return _display_title(root, relative, name)
    if not relative or kind not in ("file", "dir"):
        raise files.FilesError("请选择普通文件或文件夹")
    source = files._resolve(root, relative)
    if source == root or source.relative_to(root).as_posix() != relative:
        raise files.FilesError("请选择工作区中的原始路径")
    if relative.split("/")[0].casefold() == "scripts":
        raise files.FilesError("脚本目录由工作台管理，请改名对应的脚本节点")
    parent = relative.rpartition("/")[0]
    target = new_directory(root, parent, name, existing=source)
    if not parent and target.name.casefold() == "scripts":
        raise files.FilesError("Scripts 为脚本保留目录")
    if kind == "file":
        if not source.is_file() or source.stat().st_nlink != 1 or source.suffix.lower() not in files.TEXT_EXTS:
            raise files.FilesError("请选择可见的普通文本文件")
        if target.suffix.casefold() != source.suffix.casefold():
            raise files.FilesError("请保留原文件扩展名")
    elif not source.is_dir():
        raise files.FilesError("文件夹不存在")
    if source.name == name:
        return dict(ok=True, path=relative, name=name)
    if kind == "file":
        source.rename(target)
        return dict(ok=True, path=target.relative_to(root).as_posix(), name=target.name)
    changes = []
    for node in wb.notes.ids():
        meta = wb.notes.read_meta(node)
        folder = meta["folder"]
        if folder == relative or folder.startswith(relative + "/"):
            changes.append((meta, target.relative_to(root).as_posix() + folder[len(relative):]))
    return move_with_notes(wb, source, target, changes)


def move_with_notes(wb, source, target, changes):
    """Move and refile the affected notes under the caller's workspace write lock."""
    moved = []
    try:
        return _update_tree(wb, source, target, moved, changes)
    except Exception:
        # SQLite rolls back on either a metadata failure or a failed move. Also
        # compensate the JSON backend and a rare commit failure after the move.
        if moved:
            target.rename(source)
        if not isinstance(wb.records.repository, SQLiteRepository):
            for meta, _ in changes:
                if wb.notes.read_meta(meta["id"])["folder"] != meta["folder"]:
                    wb.notes.update_meta(meta["id"], {"folder": meta["folder"]})
        raise


def rename_item(wb, payload: dict) -> dict:
    try:
        kind, path, name = (payload.get(k) for k in ("kind","path","name"))
        if (not isinstance(path, str) or not isinstance(name, str) or not name.strip()
                or files._normalize_rel(path) != path or any(p in {".",".."} for p in path.split("/"))
                or "\\" in path or ":" in path or "\x00" in path):
            raise files.FilesError("名称或位置无效")
        with wb.notes.write_lock:
            return _rename(wb, kind, path, name.strip())
    except FileExistsError:
        return dict(ok=False, error="该位置已有同名文件、文件夹或流程图")
    except WorkbenchError as exc:
        return dict(ok=False, error=str(exc))
    except (OSError, ValueError):
        return dict(ok=False, error="无法改名，请检查文件是否被占用、已更改或没有写入权限")
