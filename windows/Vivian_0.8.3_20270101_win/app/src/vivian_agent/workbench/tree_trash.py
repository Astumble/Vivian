"""Recoverable moves of visible workspace entries. Never recursively remove files."""
import json
import os
import re
import time
from uuid import uuid4

from vivian_agent.config import DESKTOP_LOCK
from vivian_agent.shared.errors import WorkbenchError
from vivian_agent.workbench import files
from vivian_agent.workbench.project_folders import directory
from vivian_agent.workbench.tree_rename import move_with_notes


def _local(path):
    if path.is_symlink() or path.is_junction() or path.resolve() != path:
        raise ValueError("不能移动链接或工作区别名。")
    return path


def _location(root, kind, path, *, restoring=False):
    if kind == "project" and path == "":
        return None  # The first diagram shares the root with notes. Only its entry is removable.
    if (kind not in ("dir", "project", "file") or not isinstance(path, str) or not path
            or files._normalize_rel(path) != path or path.split("/")[0].casefold()=="scripts"
            or any(not p or p.startswith(".") or p.endswith((" ", ".")) or ":" in p or "\0" in p
                   or (os.name == "nt" and os.path.isreserved(p)) for p in path.split("/"))):
        raise ValueError("请选择工作区内可见的条目。")
    parent, _, leaf = path.rpartition("/")
    base = directory(root, parent)
    if leaf.casefold() in files.DENY_NAMES or files._internal(base, leaf):
        raise ValueError("不能移动工作区内部文件。")
    target = _local(base / leaf)
    if restoring:
        if os.path.lexists(target):
            raise ValueError("原位置已有同名条目，请先改名。")
        return target
    if kind == "project":
        if not files.project_title(target):
            raise ValueError("流程图已更改，请刷新后重试。")
    else:
        files._resolve(root, path)
        if kind == "file":
            if (not target.is_file() or target.stat().st_nlink != 1
                    or target.suffix.lower() not in files.TEXT_EXTS):
                raise ValueError("只能移动可见的普通文本文件。")
        elif not target.is_dir():
            raise ValueError("文件夹已更改，请刷新后重试。")
    return target


def _check_closed(path):
    # Do not move an active graph, including an older instance inside a folder.
    stack = [path]
    while stack:
        current = stack.pop()
        if os.path.lexists(current / DESKTOP_LOCK):
            raise ValueError("此文件夹中有正在使用的流程图，请先关闭对应标签或旧窗口。")
        for item in current.iterdir():
            if item.is_symlink() or item.is_junction():
                continue
            if item.is_dir() and not item.name.startswith("."):
                stack.append(item)


class TreeTrash:
    def __init__(self, wb):
        self.wb = wb
        self.base = wb.root / "tree-trash"
        self.hidden = self.base / "root-entry"

    def root_hidden(self):
        return self.hidden.is_file()

    def _entry(self, ticket):
        if not isinstance(ticket, str) or not re.fullmatch("[a-f0-9]{32}", ticket):
            raise ValueError("无效的回收记录。")
        box = _local(self.base/ticket)
        info = _local(box/"info.json")
        if not info.is_file() or info.stat().st_nlink != 1:
            raise ValueError("回收记录不可用。")
        item = json.loads(info.read_text("utf8"))
        source = _local(box/"content")
        if item["kind"] == "project" and item["path"] == "":
            source = _local(self.hidden)
            if not source.is_file() or source.read_text("ascii") != ticket:
                raise ValueError("该入口已经还原。")
        elif not source.exists():
            raise ValueError("该条目已经还原。")
        return item, source

    def _items(self):
        entries = []
        if self.base.is_dir():
            for child in self.base.iterdir():
                try:
                    item, _ = self._entry(child.name)
                    entries.append(dict(ticket=child.name, **{k:item[k] for k in ("kind","path","name","date")}))
                except (KeyError, OSError, ValueError, TypeError):
                    continue
        return sorted(entries, key=lambda row: row["date"], reverse=True)

    def _trash(self, data):
        if data.get("confirm") is not True:
            raise ValueError("请先确认删除范围。")
        wb = self.wb
        kind, path = data["kind"], data["path"]
        source = _location(wb.workspace, kind, path)
        if source is None and self.root_hidden():
            raise ValueError("该入口已在回收站。")
        changes = []
        if source is not None and source.is_dir():
            _check_closed(source)
        if kind == "dir":
            for node in wb.notes.ids():
                meta = wb.notes.read_meta(node)
                if meta["folder"] == path or meta["folder"].startswith(path+"/"):
                    changes.append((meta, ""))
        title = files.project_title(source or wb.workspace) if kind=="project" else source.name
        ticket = uuid4().hex
        box = self.base / ticket
        box.mkdir(parents=True)
        item = dict(kind=kind, path=path, name=title or "工作区流程图", date=time.time_ns(),
                    folders={m["id"]:m["folder"] for m, _ in changes})
        with (box/"info.json").open("x", encoding="utf8") as f:
            json.dump(item, f, ensure_ascii=False)
        if source is None:
            with self.hidden.open("x", encoding="ascii") as f:
                f.write(ticket)
        else:
            move_with_notes(wb, source, box/"content", changes)
        return dict(ticket=ticket, moved=len(changes))

    def _restore(self, ticket):
        wb = self.wb
        item, source = self._entry(ticket)
        path, kind = item["path"], item["kind"]
        target = _location(wb.workspace, kind, path, restoring=True)
        if target is None:
            source.rename(self.base/ticket/"restored")
        else:
            if (kind=="file" and (not source.is_file() or source.stat().st_nlink != 1
                    or target.suffix.lower() not in files.TEXT_EXTS)) or (kind!="file" and not source.is_dir()):
                raise ValueError("回收内容已改变，请检查。")
            changes = []
            if kind=="dir":
                available = set(wb.notes.ids())
                for node, folder in item["folders"].items():
                    if node not in available or not (folder == path or folder.startswith(path+"/")):
                        continue
                    meta = wb.notes.read_meta(node)
                    if not meta["folder"] and all(p and not p.startswith(".") and "\\" not in p and ":" not in p
                                                  for p in folder.split("/")):
                        changes.append((meta, folder))
            move_with_notes(wb, source, target, changes)
        return dict(kind=kind, path=path)

    def request(self, data):
        with self.wb.notes.write_lock:
            try:
                _local(self.base)
                if data["action"] == "trash-list":
                    return dict(items=self._items())
                if data["action"] == "restore":
                    return self._restore(data["ticket"])
                return self._trash(data)
            except WorkbenchError as exc:
                raise ValueError(str(exc)) from exc
            except OSError as exc:
                raise ValueError("该条目已更改、正被占用或不可写，请刷新后重试。") from exc
