"""Preview and commit a merge of managed Minimal tool directories."""
import hashlib
import json
from pathlib import Path
import re
import shutil
import stat
import uuid

from vivian_agent.shared.atomic_io import write_json_atomic
from vivian_agent.shared.errors import WorkbenchError


def valid_name(name):
    if (not isinstance(name, str) or name.strip() != name or not re.fullmatch(r"[\w -]{1,60}", name)
            or re.fullmatch(r"CON|PRN|AUX|NUL|COM[1-9¹²³]|LPT[1-9¹²³]", name, re.I)):
        raise ValueError("工作区名称限 1–60 个汉字、字母、数字、空格、横线或下划线，不能使用设备名。")
    return name


def directory(name):
    return "agent_workspaces/" + valid_name(name) if name else "agent_workspace"


def plain(path):
    if path.is_symlink() or getattr(path, "is_junction", lambda: False)() or path.resolve() != path:
        raise ValueError("工作区含链接或重定向，已停止整合。")
    return path


def digest(source):
    if isinstance(source, bytes):
        return hashlib.sha256(source).hexdigest()
    h = hashlib.sha256()
    with plain(source).open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def walk(folder):
    for item in sorted(folder.iterdir()):
        info = plain(item).lstat()
        if item.name.startswith(".") or getattr(info, "st_file_attributes", 0) & 0x402:
            raise ValueError("含隐藏文件或重解析点，请先检查 " + item.name)
        if stat.S_ISDIR(info.st_mode):
            yield from walk(item)
        elif stat.S_ISREG(info.st_mode) and info.st_nlink == 1:
            yield item
        else:
            raise ValueError("无法安全整合特殊文件或硬链接。")


class Plan:
    def __init__(self, wb, data):
        ids = data.get("ids")
        if not isinstance(ids, list) or not ids or not all(isinstance(i, str) for i in ids):
            raise ValueError("请先选择笔记。")
        self.wb = wb
        self.notes = [wb.notes.read(i) for i in sorted(set(ids))]
        self.target = valid_name(data.get("name"))
        self.root = plain(wb.workspace / "agent_workspaces")
        self.sources = {n["meta"]["agent_area"] for n in self.notes}
        others = [wb.notes.read_meta(i) for i in wb.notes.ids() if i not in ids]
        other_names = {n["agent_area"] for n in others}
        names = self.sources | {self.target}
        self.shared = names & other_names
        for n in self.notes:
            meta = n["meta"]
            if meta["kind"] != "note" or not wb.zones.enforce(meta, "write_note")["allowed"]:
                raise ValueError("请选择可写的普通笔记。")
            for name in (meta["agent_area"], self.target):
                if not wb.zones.enforce(meta, "write_path", path=directory(name))["allowed"]:
                    raise ValueError("笔记的权限范围不允许访问该工作区。")
        existing = {p.name for p in self.root.iterdir()} if self.root.exists() else set()
        if len({s.casefold() for s in existing | names | other_names}) != len(existing | names | other_names):
            raise ValueError("工作区名称大小写冲突，请按原名称输入。")
        if self.target in existing and self.target not in self.sources | other_names:
            raise ValueError("目标已存在且未关联笔记，请另选名称以保护原文件。")
        self.paths = {}
        self.entries = []
        self.files = {}
        self.hashes = {}
        self.folders = set()
        self.duplicates = self.renamed = self.reused = 0
        order = [self.target, *sorted(self.sources - {self.target})]
        for name in order:
            if not name and data.get("import_default") is not True:
                continue
            folder = plain(wb.workspace / directory(name))
            if not folder.exists():
                if name and name in self.sources | other_names:
                    raise ValueError("已关联的工作区丢失，请先检查 " + name)
                continue
            self.paths[name] = folder
            for item in walk(folder):
                self.add(item, item.relative_to(folder), directory(name))
        for n in self.notes:
            m, tabs = n["meta"], n["tabs"]
            body = f"# {m['title']}\n\n## 任务\n{tabs['task']}\n\n## 上下文\n{tabs['context']}\n\n## 操作记录\n{tabs['log']}"
            self.add(body.encode("utf-8"), Path("笔记") / (m["id"] + ".md"), m["id"])
        self.manifest = dict(target=self.target, notes=[n["meta"] for n in self.notes],
                             sources=list(self.paths), shared=sorted(self.shared), entries=self.entries,
                             others=[n["id"] for n in others if n["agent_area"] in names])
        self.token = digest(json.dumps(self.manifest, sort_keys=True).encode())

    def add(self, source, rel, origin):
        checksum = digest(source)
        if checksum in self.hashes:
            dest = self.hashes[checksum]
            if isinstance(source, bytes) and dest == rel:
                self.reused += 1
            else:
                self.duplicates += 1
        else:
            if any(p.as_posix().casefold() in self.files for p in rel.parents):
                raise ValueError("存在文件与目录同名冲突，请先改名。")
            dest, i = rel, 1
            while dest.as_posix().casefold() in self.files or dest.as_posix().casefold() in self.folders:
                i += 1
                dest = rel.with_name(f"{rel.stem} ({i}){rel.suffix}")
            self.renamed += dest != rel
            self.folders.update(p.as_posix().casefold() for p in dest.parents)
            self.files[dest.as_posix().casefold()] = (dest, source, checksum)
            self.hashes[checksum] = dest
        self.entries.append([origin, rel.as_posix(), dest.as_posix(), checksum])

    def preview(self):
        return dict(ok=True, token=self.token, name=self.target, sources=sorted(self.sources - {""}),
                    shared=sorted(self.shared - {""}), count=len(self.files), duplicates=self.duplicates,
                    reused=self.reused, renamed=self.renamed, imported_default="" in self.paths,
                    changes=[e[:3] for e in self.entries if e[1] != e[2]][:30])

    def commit(self, data):
        wb = self.wb
        backup = plain(plain(wb.root) / "area-backups") / uuid.uuid4().hex
        stage = backup / "staging"
        stage.mkdir(parents=True)
        write_json_atomic(backup / "manifest.json", self.manifest)
        for dest, source, checksum in self.files.values():
            output = stage / dest
            output.parent.mkdir(parents=True, exist_ok=True)
            if isinstance(source, bytes):
                output.write_bytes(source)
            else:
                shutil.copy2(plain(source), output)
            if digest(output) != checksum:
                raise ValueError("复制校验失败，原文件已保留。")
        if Plan(wb, data).token != self.token:
            raise ValueError("整合期间文件发生变化，请重新预览。")
        self.root.mkdir(exist_ok=True)
        target = self.root / self.target
        moved, changed = [], []
        installed = False
        try:
            for name, path in self.paths.items():
                if not name or (name != self.target and name in self.shared):
                    continue
                old = backup / "originals" / name
                old.parent.mkdir(exist_ok=True)
                plain(path).rename(old)
                moved.append((old, path))
            stage.rename(target)
            installed = True
            for note in self.notes:
                meta = note["meta"]
                changed.append(meta)
                wb.notes.update_meta(meta["id"], {"agent_area": self.target})
        except Exception:
            if installed:
                target.rename(stage)
            for old, path in reversed(moved):
                old.rename(path)
            for meta in changed:
                wb.records.write(wb.notes.note_dir(meta["id"]) / "meta.json", meta)
            raise
        return dict(self.preview(), backup=backup.relative_to(wb.workspace).as_posix())


def areas(wb, data, *, apply=False):
    if not wb.notes.area_lock.acquire(blocking=False):
        return {"ok": False, "error": "智能体或其他整合正在使用工作区，请稍后重试。"}
    try:
        with wb.notes.write_lock:
            plan = Plan(wb, data)
            if not apply:
                return plan.preview()
            if data.get("confirm") is not True or data.get("token") != plan.token:
                raise ValueError("尚未确认或数据已变更，请重新预览。")
            return plan.commit(data)
    except (OSError, ValueError, WorkbenchError, RuntimeError) as exc:
        return {"ok": False, "error": str(exc)}
    finally:
        wb.notes.area_lock.release()
