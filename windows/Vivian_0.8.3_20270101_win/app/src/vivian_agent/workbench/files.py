"""
项目文件浏览器（只读）：给主窗口「项目文件（只读）」树提供目录列表与文本预览。

所属层：领域层（workbench）。
上游调用者：workbench/api.py（WorkbenchService.list_files / read_file）。
下游依赖：仅标准库；不读写 .fusion-workbench（那是笔记域，由 NoteStore 管）。

为什么单独成文件：
  它是"工作区文件系统"的只读视图，和笔记/箭头/方框是不同职责；分开后两边都小，
  也方便把安全边界（路径越界、symlink、扩展名、大小上限）集中在一个文件里审。

安全边界（A1 决策：项目文件只读）：
  1. 只允许工作区根之内的路径：resolve() 后必须 relative_to(root)，挡掉 ../ 与绝对路径；
  2. 拒绝 symlink 逃逸：列表时跳过 symlink，读取时 resolve 后仍做 ① 的包含检查；
  3. 只列文本类扩展名（白名单），只读不写；
  4. 拒绝目录清单（.git / raven / dist / build / node_modules / .venv / 缓存目录…）；
  5. 单目录最多 500 项；单文件最多 512KB（超出截断并标 truncated）。
"""

from __future__ import annotations

import json
import os
import re
from pathlib import Path

from vivian_agent.shared.errors import WorkbenchError

TEXT_EXTS = {
    ".md", ".txt", ".py", ".js", ".mjs", ".ts", ".json", ".css", ".html", ".htm",
    ".cmd", ".ps1", ".yml", ".yaml", ".toml", ".ini", ".log", ".sql", ".xml", ".csv",
    ".c", ".h", ".cs", ".sh", ".bat",
}
DENY_NAMES = {
    "raven", "dist", "build", "node_modules", "__pycache__", ".venv", "venv",
    "_archive", "_archive-dsh", "electron_app", "screenshots", ".fusion-store",
    ".fusion-skills", ".fusion-workbench", ".pytest_cache", ".vscode", "plugins",
}
MAX_ENTRIES = 500
MAX_READ_BYTES = 512 * 1024
MARK = "Vivian.flow.json"
_DRIVE_RE = re.compile(r"^[A-Za-z]:")


class FilesError(WorkbenchError):
    """文件浏览器错误（路径越界 / 被拒目录 / 非文本 / 不存在）。"""


def marker(project: Path) -> str:
    """目录树和桌面打开入口共用同一个标记格式。"""
    path = project / MARK
    if not path.is_file() or path.resolve() != path or path.stat().st_size > 4096:
        raise ValueError("无法识别流程图。")
    data = json.loads(path.read_text("utf-8"))
    if (not isinstance(data, dict) or data.get("format") != "Vivian.flow/1"
            or not isinstance(data.get("title"), str) or not data["title"].strip()):
        raise ValueError("流程图格式不支持。")
    return data["title"]


def project_title(path: Path) -> str | None:
    """仅完整项目折叠成流程图，普通目录和用户自建 JSON 不变。"""
    base = path / ".fusion-workbench"
    if not base.is_dir() or base.is_symlink() or base.is_junction():
        return None
    try:
        return marker(path)
    except (ValueError, OSError, RecursionError):
        return None


def _normalize_rel(path: str) -> str:
    """把输入的相对路径规整成 posix 形式（空串 = 工作区根）。"""
    raw = str(path or "").strip().replace("\\", "/")
    if raw.startswith("/"):
        raise FilesError("只接受工作区内的相对路径")
    while raw.startswith("./"):
        raw = raw[2:]
    return raw.strip("/")


def _resolve(root: Path, rel: str) -> Path:
    """
    把相对路径解析成工作区内的真实路径。

    参数：
        root: 工作区根（已 resolve）。
        rel: 用户给的相对路径（posix 或反斜杠都可）。

    返回：
        解析后的绝对路径（保证在 root 之内）。

    异常：
        FilesError: 绝对路径 / 盘符 / .. 越界 / 指向被拒目录或隐藏目录。
    """
    normalized = _normalize_rel(rel)
    if normalized in ("", "."):
        return root
    if _DRIVE_RE.match(normalized):
        raise FilesError(f"只接受工作区内的相对路径: {rel}")
    parts = [part for part in normalized.split("/") if part not in ("", ".")]
    if any(part == ".." for part in parts):
        raise FilesError(f"路径不允许包含 ..: {rel}")
    target = root
    for part in parts:
        if part.casefold() in DENY_NAMES or _internal(target, part):
            raise FilesError(f"该目录不对外开放: {part}")
        if (part.startswith(".") or part.endswith((" ", ".")) or ":" in part or "\x00" in part
                or (os.name == "nt" and os.path.isreserved(part))):
            raise FilesError("请使用可见的工作区相对路径")
        target /= part
        if target.is_symlink() or target.is_junction():
            raise FilesError("不能通过链接访问工作区文件")
        if project_title(target):
            raise FilesError("请在对应流程图中管理该项目的文件")
    try:
        real = target.resolve()
        real.relative_to(root)
        if real != target:
            raise FilesError("不能使用工作区别名或链接")
    except (OSError, ValueError) as error:
        raise FilesError(f"路径越出工作区: {rel}") from error
    return real


def _internal(parent: Path, name: str) -> bool:
    return name.casefold() in {"flows", "native_app", "vivian.flow.json", "vivianlive2d"} and (parent / ".fusion-workbench").is_dir()


def _roots(root: Path) -> list[dict[str, str]]:
    """可切换的工作区根目录列表（顶层目录里去掉被拒/隐藏的）。"""
    rows: list[dict[str, str]] = []
    try:
        children = sorted(root.iterdir(), key=lambda item: item.name.lower())
    except OSError:
        return rows
    for child in children:
        if not child.is_dir() or child.is_symlink() or child.is_junction():
            continue
        if (_internal(root, child.name) or child.name.casefold() in DENY_NAMES
                or child.name.startswith(".") or project_title(child)):
            continue
        rows.append({"name": child.name, "path": child.name})
    return rows


def list_directory(workspace: Path, rel: str = "") -> dict:
    """
    列出工作区内某个目录（目录、独立流程图和文本类文件）。

    参数：
        workspace: 工作区根。
        rel: 相对路径（空 = 根）。

    返回：
        {ok, path, parent, roots, entries:[{name,path,type,ext,size}], truncated}
    """
    root = Path(workspace).resolve()
    target = _resolve(root, rel)
    if not target.is_dir():
        raise FilesError(f"不是目录: {rel or '.'}")
    normalized = _normalize_rel(rel)
    parent = ""
    if normalized:
        parent_path = target.parent
        if parent_path != root:
            parent = parent_path.relative_to(root).as_posix()
    entries, truncated = _directory_entries(root, target)
    return {
        "ok": True,
        "path": normalized,
        "parent": parent,
        "roots": _roots(root),
        "entries": entries,
        "truncated": truncated,
    }


def read_text(workspace: Path, rel: str) -> dict:
    """
    读一个工作区文本文件（只读；超 512KB 截断）。

    参数：
        workspace: 工作区根。
        rel: 相对文件路径。

    返回：
        {ok, path, ext, text, bytes, truncated}
    """
    root = Path(workspace).resolve()
    target = _resolve(root, rel)
    if not target.is_file():
        raise FilesError(f"不是文件: {rel or '.'}")
    if target.suffix.lower() not in TEXT_EXTS:
        raise FilesError(f"只读文本类文件，不支持: {target.suffix or '(无扩展名)'}")
    try:
        size = target.stat().st_size
        with target.open("rb") as handle:
            data = handle.read(MAX_READ_BYTES)
    except OSError as error:
        raise FilesError(f"文件读不出来: {type(error).__name__}") from error
    return {
        "ok": True,
        "path": target.relative_to(root).as_posix(),
        "ext": target.suffix.lower(),
        "text": data.decode("utf-8", errors="replace"),
        "bytes": size,
        "truncated": size > MAX_READ_BYTES,
    }


def _directory_entries(root: Path, target: Path) -> tuple[list[dict], bool]:
    entries: list[dict] = []
    truncated = False
    try:
        children = sorted(target.iterdir(), key=lambda item: (not item.is_dir(), item.name.lower()))
    except OSError as error:
        raise FilesError(f"目录读不出来: {type(error).__name__}") from error
    for child in children:
        if child.is_symlink() or child.is_junction():
            continue
        if _internal(target, child.name) or child.name.startswith(".") or child.name.casefold() in DENY_NAMES:
            continue
        if child.is_dir():
            title = project_title(child)
            entries.append(
                {"name": title or child.name, "path": child.relative_to(root).as_posix(),
                 "type": "project" if title else "dir", "ext": "", "size": None}
            )
        elif child.suffix.lower() in TEXT_EXTS:
            try:
                size = child.stat().st_size
            except OSError:
                size = None
            entries.append(
                {
                    "name": child.name,
                    "path": child.relative_to(root).as_posix(),
                    "type": "file",
                    "ext": child.suffix.lower(),
                    "size": size,
                }
            )
        if len(entries) >= MAX_ENTRIES:
            truncated = True
            break
    return entries, truncated
