"""Desktop-only operations. The desktop hosts a workspace tree and diagram tabs."""
import hashlib
import json
import os
from pathlib import Path
import re
from tempfile import TemporaryDirectory
import threading
from uuid import uuid4

from vivian_agent.config import WORKBENCH_DIR
from vivian_agent.workbench.journal import page
from vivian_agent.workbench.tree_trash import TreeTrash
from vivian_agent.workbench.files import MARK, FilesError, marker
from vivian_agent.workbench.project_folders import new_directory
from vivian_agent.infrastructure.storage import DB
from native_app.analysis_template import enable, seed_analysis
from native_app.deliveries import deliver
from native_app.delivery_files import guard
from native_app.graph_nodes import read_result
from native_app.templates import TEMPLATES, seed
from native_app.selection import Suggestions
from native_app.personal import local_profile, preferences

TEXT = {".py", ".js", ".ts", ".md", ".txt", ".json", ".yaml", ".yml", ".css", ".html", ".toml", ".ps1", ".csv"}
LOCK = threading.RLock()


def save(path, data):
    """Replace a whole UTF-8 document only once all bytes have been written."""
    temp = path.with_name("." + uuid4().hex + ".tmp")
    with temp.open("xb") as stream:
        stream.write(data)
        stream.flush()
        os.fsync(stream.fileno())
    temp.replace(path)


def encode(value):
    return json.dumps(value, ensure_ascii=False, indent=2).encode()


def folder(raw):
    p = Path(raw)
    if not p.is_absolute() or str(p).startswith("\\\\") or not p.is_dir() or p.resolve() != p:
        raise ValueError("请填写本机已有文件夹的绝对路径，不能使用链接。")
    return p


def create_in_folder(workspace: Path, data: dict) -> dict:
    """Prepare a complete diagram before publishing it to the selected folder."""
    template = data.get("template", "")
    if template and template != "analysis" and template not in TEMPLATES:
        raise ValueError("请选择有效模板。")
    title = data["title"].strip()
    if not 1 <= len(title) <= 80:
        raise ValueError("请填写 1 至 80 字的流程图名称。")
    try:
        target = new_directory(workspace, data["parent"], title)
        with TemporaryDirectory(dir=target.parent, prefix=".new-flow-") as temp:
            pending = Path(temp) / "project"
            (pending / WORKBENCH_DIR).mkdir(parents=True)
            if template == "analysis":
                seed_analysis(pending, data.get("sample") is True, data.get("grant") is True, data.get("review") is True)
            elif template:
                seed(pending, template, data.get("sample") is True)
            (pending / MARK).write_bytes(encode(dict(format="Vivian.flow/1", title=title)))
            pending.rename(target)
    except FilesError as error:
        raise ValueError(str(error)) from error
    except FileExistsError as error:
        raise ValueError("该位置已有同名文件、文件夹或流程图。") from error
    return dict(path=str(target), title=title)


def diagram_path(raw: str) -> Path:
    """同时接受流程图目录和标记文件的路径。"""
    path = Path(raw.strip().strip('"'))
    return folder(path.parent if path.name == MARK and path.is_file() else path)


def project_path(raw: str) -> Path:
    """从任务入口只能打开明确指定的完整图，失败时不创建默认项目。"""
    path = diagram_path(raw)
    marker(path)
    folder(path / WORKBENCH_DIR)
    return path


def node_count(path: Path) -> int | None:
    """旧版默认使用文件存储。其他后端不估算节点数量。"""
    base = path / WORKBENCH_DIR
    nodes = base / "nodes"
    if nodes.resolve() != nodes or (base / DB).exists() or not nodes.is_dir():
        return None
    return sum(1 for p in nodes.iterdir() if p.is_dir() and not p.name.startswith(".") and p.resolve() == p)


def previous_entries(current: Path) -> list[dict]:
    """仅在用户请求时查找同级发行目录中的默认工作区和命名图。"""
    root = Path(__file__).resolve().parents[2]
    entries = []
    for release in root.glob("Vivian_*_win"):
        match = re.fullmatch(r"Vivian_(0\.4\.0|0\.5\.[01]|0\.6\.[01])_\d{8}_win", release.name)
        base = release / ".fusion-dev" / "Workspace" / "Flows"
        if not match or base.resolve() != base:
            continue
        if match[1] == "0.6.1":
            entries.extend(_old_diagrams(release, match[1]))
        work = base.parent / WORKBENCH_DIR
        if work.is_dir() and work.resolve() == work:
            entries.append(dict(title="默认工作区", path=str(base.parent), version=match[1],
                                default=True, count=node_count(base.parent)))
        for directory in (base, base.parent):
            if directory != current and directory.is_dir():
                entries.extend(_old_diagrams(directory, match[1]))
    return entries


def _old_diagrams(directory: Path, version: str) -> list[dict]:
    entries = []
    for path in directory.iterdir():
        try:
            if path.is_dir() and path.resolve() == path and (path / MARK).is_file():
                entries.append(dict(title=marker(path), path=str(path), version=version, count=node_count(path)))
        except (ValueError, OSError, AttributeError):
            continue
    return entries


def script(wb, data):
    """Limit the editor to text files under this script node. Never execute them."""
    note = data["node"]
    if note not in wb.notes.ids() or wb.notes.read_meta(note)["kind"] != "script":
        raise ValueError("请先新建脚本节点。")
    base = wb.workspace / "Scripts" / note
    if base.resolve() != base:
        raise ValueError("不能使用链接。")
    base.mkdir(parents=True, exist_ok=True)
    if data["action"] == "files":
        names = []
        for parent, dirs, files in base.walk():
            dirs[:] = [d for d in dirs if (parent / d).resolve() == parent / d and not d.startswith(".")]
            names.extend(f.relative_to(base).as_posix() for name in files
                         if (f := parent / name).suffix.lower() in TEXT and f.resolve() == f)
        return dict(files=sorted(names), folder=str(base))
    name = data["file"]
    parts = name.split("/")
    if any(not re.fullmatch(r"[\w][\w. -]{0,99}", s) or s.endswith((" ", ".")) or
           os.path.isreserved(s) for s in parts):
        raise ValueError("使用相对文件名，例如 src/main.py。")
    p = base.joinpath(*parts)
    if p.resolve() != p or p.suffix.lower() not in TEXT or (p.exists() and p.stat().st_nlink != 1):
        raise ValueError("只支持普通文本、源码和配置文件。")
    if p.exists() and p.stat().st_size > 512000:
        raise ValueError("文件超过 500 KB。")
    content = p.read_bytes() if p.exists() else None
    rev = hashlib.sha256(content).hexdigest() if content is not None else ""
    if data["action"] == "save":
        guard(wb, note, p)
        if data["rev"] != rev:
            raise ValueError("文件已在其他位置修改，请重新打开再保存。")
        content = data["content"].encode()
        if len(content) > 512000:
            raise ValueError("文件超过 500 KB。")
        p.parent.mkdir(parents=True, exist_ok=True)
        save(p, content)
        rev = hashlib.sha256(content).hexdigest()
    return dict(content=(content or b"").decode(), rev=rev)


class Studio:
    """Preferences and layout are scoped to a workspace. Location changes never move old files."""

    def __init__(self, wb):
        self.wb = wb
        self.trash = TreeTrash(wb)
        self.suggestions = Suggestions(wb)
        self.file = wb.root / "studio.json"
        self.config = json.loads(self.file.read_text("utf8")) if self.file.exists() else {}
        self.default = Path(os.environ.get("VIVIAN_LIBRARY") or wb.workspace)

    def request(self, data):
        try:
            if data["action"] in ("suggest", "stop-suggestion"):
                # 等待外部进程时必须让出 Studio 锁，允许其他窗口读取或取消。
                return dict(ok=True, **self.suggestions.run(data, script))
            with LOCK:
                return dict(ok=True, **self.execute(data))
        except (KeyError, OSError, ValueError, TypeError, AttributeError) as exc:
            return dict(ok=False, error=str(exc) if type(exc) is ValueError else "检查文件夹、权限和文件格式。")

    def remember(self, node):
        if node not in self.wb.notes.ids():
            raise ValueError("节点已移除。")
        recent = [node] + [n for n in self.config.get("recentNodes", []) if n != node][:11]
        cfg = dict(self.config, recentNodes=recent)
        save(self.file, encode(cfg))
        self.config = cfg
        return dict(recentNodes=recent)

    def execute(self, data):
        op, wb = data["action"], self.wb
        if op in ("trash", "restore", "trash-list"):
            return self.trash.request(data)
        if op == "create-in-folder":
            return create_in_folder(wb.workspace, data)
        if op in ("profile", "save-profile"):
            return dict(profile=local_profile(save, data["profile"] if op == "save-profile" else None))
        if op == "recent-node":
            return self.remember(data["node"])
        if op == "project-file":
            # Only materialize an unmarked workspace on explicit open. Never replace a user's marker.
            root = folder(wb.workspace)
            folder(root / WORKBENCH_DIR)
            path = root / MARK
            if not path.exists():
                with path.open("xb") as stream:
                    stream.write(encode(dict(format="Vivian.flow/1", title=root.name)))
            marker(root)
            return dict(path=str(path))
        if op == "activity":
            node = data["node"]
            if not isinstance(node, str) or node not in wb.notes.ids():
                raise ValueError("节点不可用")
            if not wb.zones.enforce(wb.notes.read_meta(node), "read")["allowed"]:
                raise ValueError("节点不可用")
            return page(wb.root, node, int(data.get("before", 0)), int(data.get("known", -1)))
        if op == "read-result":
            return read_result(wb, data["run"], data["index"])
        if op == "enable-script":
            return enable(wb, data["node"], data.get("confirm") is True)
        if op == "ready":
            ticket = os.environ.pop("VIVIAN_OPEN_TICKET", "")
            if re.fullmatch("[0-9a-f]{32}", ticket):
                directory = wb.workspace / ".m9-tmp"
                directory.mkdir(exist_ok=True)
                (folder(directory) / ("flow-" + ticket)).touch(exist_ok=False)
            return {}
        if op in ("inventory", "preview", "deliver", "history", "rollback", "send-review", "check-review"):
            return deliver(wb, data, self.config, script, save)
        if op in ("files", "read", "save"):
            return script(wb, data)
        if op == "settings":
            key, color = data["key"], data["theme"]
            if key not in ("n", "j", "m") or color not in ("rose", "iris", "ink"):
                raise ValueError("检查外观或按键。")
            options = preferences(data.get("preferences", self.config.get("preferences", {})))
            cfg = dict(self.config, key=key, theme=color, library=str(folder(data["library"])), preferences=options)
            save(self.file, encode(cfg))
            self.config = cfg
        if op == "bind":
            node, room = data["node"], data["room"]
            if node not in wb.notes.ids() or not re.fullmatch("[0-9a-f]{32}", room):
                raise ValueError("房间或节点有误。")
            cfg = dict(self.config, rooms={**self.config.get("rooms", {}), node: room})
            save(self.file, encode(cfg))
            self.config = cfg
            return {}
        library = Path(self.config.get("library", self.default))
        if op == "unlink-external":
            path = Path(data["path"])
            if (data.get("confirm") is not True or path.is_relative_to(wb.workspace)
                    or not any(Path(e["path"]) == path for e in self.catalog(library)["entries"])):
                raise ValueError("请选择侧栏中的外部流程图。")
            hidden = [p for p in self.config.get("unlisted", []) if Path(p) != path]
            cfg = dict(self.config, unlisted=hidden+[str(path)])
            save(self.file, encode(cfg))
            self.config = cfg
            return {}
        if op == "previous":
            return dict(entries=previous_entries(library))
        if op == "open":
            path = diagram_path(data["path"])
            if path == wb.workspace:
                self.execute({"action": "project-file"})
                return dict(path=str(path), current=True)
            return self.launch(data, library if library.is_dir() and library.resolve() == library else path.parent)
        if op == "create":
            address = data.get("address", "").strip().strip('"')
            if not address and "parent" in data:
                return create_in_folder(wb.workspace, data)
            return self.launch(data, folder(address or library))
        return self.catalog(library)

    def catalog(self, library: Path) -> dict:
        """展示项目和最近使用的流程图。"""
        wb = self.wb
        entries = []
        if library.is_dir() and library.resolve() == library:
            for path in library.iterdir():
                if path.is_dir() and path.resolve() == path and (path / MARK).is_file():
                    try:
                        entries.append(dict(title=marker(path), path=str(path), count=node_count(path)))
                    except (ValueError, OSError, AttributeError):
                        continue
        seen = {entry["path"] for entry in entries}
        for item in self.config.get("recent", [])[:25]:
            try:
                if item not in seen:
                    path = folder(item)
                    entries.insert(0, dict(title=marker(path), path=item, count=node_count(path)))
                    seen.add(item)
            except (OSError, ValueError, TypeError, AttributeError):
                continue
        unlisted = {Path(p) for p in self.config.get("unlisted", [])}
        for entry in entries:
            if Path(entry["path"]) in unlisted:
                entry["unlisted"] = True
        title = marker(wb.workspace) if (wb.workspace / MARK).is_file() else wb.workspace.name
        nodes = set(wb.notes.ids())
        return dict(rootHidden=self.trash.root_hidden(), library=str(library), title=title, path=str(wb.workspace), entries=entries,
                    preferences=preferences(self.config.get("preferences", {})),
                    recentNodes=[n for n in self.config.get("recentNodes", []) if n in nodes][:12],
                    theme=self.config.get("theme", "iris"), key=self.config.get("key", "n"),
                    rooms={k: v for k, v in self.config.get("rooms", {}).items() if k in nodes},
                    planned=(wb.root / "orchestration.json").is_file(), template=self.config.get("template", ""),
                    inputs=[k for k in self.config.get("inputs", []) if k in nodes],
                    review=self.config.get("review", "") if self.config.get("review") in nodes else "")

    def launch(self, data, library):
        if data["action"] == "create":
            template = data.get("template", "")
            if template and template != "analysis" and template not in TEMPLATES:
                raise ValueError("请选择有效模板。")
            title = data["title"].strip()
            if not title or len(title) > 80:
                raise ValueError("请填写 1 至 80 字的名称。")
            path = library / (re.sub(r"[^\w-]", "_", title)[:26] + "-" + uuid4().hex[:10])
            path.mkdir()
            (path / WORKBENCH_DIR).mkdir()
            if template == "analysis":
                seed_analysis(path, data.get("sample") is True, data.get("grant") is True, data.get("review") is True)
            elif template:
                seed(path, template, data.get("sample") is True)
            save(path / MARK, encode(dict(format="Vivian.flow/1", title=title)))
        else:
            path = diagram_path(data["path"])
            if data.get("previous_default") is True:
                if not any(e.get("default") and Path(e["path"]) == path for e in previous_entries(library)):
                    raise ValueError("找不到旧版默认工作区，请重新查找。")
            else:
                marker(path)
            folder(path / WORKBENCH_DIR)
        if path == self.wb.workspace:
            raise ValueError("已在当前窗口打开。")
        title = marker(path) if (path / MARK).is_file() else path.name
        if not data.get("previous_default"):
            recent = [p for p in self.config.get("recent", []) if p != str(path)]
            cfg = dict(self.config, recent=recent[-24:] + [str(path)],
                       unlisted=[p for p in self.config.get("unlisted", []) if Path(p) != path])
            try:
                save(self.file, encode(cfg))
                self.config = cfg
            except OSError:
                return dict(path=str(path), title=title, warning="最近项目未保存。")
        return dict(path=str(path), title=title)
