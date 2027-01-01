"""桌面交付层。所有变更限定在一个脚本节点，按相对路径、权限和字节基线复核。"""
import difflib
from hashlib import sha256
import json
import os
from pathlib import Path
import re
from typing import Any

from native_app.templates import TEMPLATES


def digest(data: bytes) -> str:
    return sha256(data).hexdigest()


def checked(root: Path, name: str) -> Path:
    """禁止借助链接、硬链接、设备名和盘符跨越节点及交付目录。"""
    path = root
    if path.resolve() != path:
        raise ValueError("目录不能是链接。")
    for part in name.split("/"):
        if not re.fullmatch(r"[\w][\w. -]{0,99}", part) or part.endswith((" ", ".")) or os.path.isreserved(part):
            raise ValueError("请使用普通相对路径。")
        path = path / part
        if path.is_symlink() or path.is_junction() or path.resolve() != path:
            raise ValueError("不能使用链接。")
    if path.is_file() and path.stat().st_nlink != 1:
        raise ValueError("不能使用硬链接。")
    return path


def guard(wb: Any, key: str, path: Path) -> None:
    if key not in wb.notes.ids() or wb.flows.stopped():
        raise ValueError("节点不存在或工作区已急停。")
    meta = wb.notes.read_meta(key)
    if not wb.zones.enforce(meta, "write_path", path=str(path))["allowed"]:
        raise ValueError("当前节点无权写入该位置。")


def base_for(wb: Any, key: str) -> Path:
    if key not in wb.notes.ids() or wb.notes.read_meta(key)["kind"] != "script":
        raise ValueError("请先选择脚本文件夹节点。")
    return checked(wb.workspace, "Scripts/" + key)


def group(name: str) -> str:
    ext = Path(name).suffix.lower()
    if ext in {".md", ".txt", ".pdf", ".docx", ".pptx"}:
        return "文档"
    if ext in {".csv", ".json", ".xlsx", ".yaml", ".toml", ".yml"}:
        return "数据"
    if ext in {".jpg", ".png", ".gif", ".svg", ".webp"}:
        return "图片"
    if ext in {".py", ".js", ".ts", ".css", ".html", ".ps1"}:
        return "源码"
    return "其他"


def candidates(base: Path) -> list[str]:
    """只列出用户放入此节点的常规文件，不跟随目录链接。"""
    result = []
    for parent, dirs, names in base.walk():
        dirs[:] = [d for d in dirs if not d.startswith(".") and d != "已整理"
                   and not (parent / d).is_junction() and not (parent / d).is_symlink()]
        for name in names:
            rel = (parent / name).relative_to(base).as_posix()
            try:
                if checked(base, rel).is_file():
                    result.append(rel)
            except ValueError:
                continue
    return sorted(result)


def fingerprint(path: Path) -> str:
    if not path.is_file() or path.stat().st_size > 100 * 1024 * 1024:
        raise ValueError("请选择不超过 100 MiB 的普通文件。")
    h = sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def move_plan(wb: Any, key: str, names: list[str]) -> list[dict]:
    base = base_for(wb, key)
    if not isinstance(names, list) or not 1 <= len(names) <= 100 or len(set(map(str.casefold, names))) != len(names):
        raise ValueError("请选择 1 至 100 个不同的文件。")
    moves = []
    for name in names:
        if name.split("/")[0] == "已整理":
            raise ValueError("请移除已整理的条目。")
        src = checked(base, name)
        target = f"已整理/{group(name)}/{name}"
        dst = checked(base, target)
        guard(wb, key, src)
        guard(wb, key, dst)
        if dst.exists():
            raise ValueError("目标已存在，请先核对：" + target)
        moves.append(dict(source=name, target=target, sha256=fingerprint(src)))
    return moves


def relocate(wb: Any, key: str, moves: list[dict], reverse: bool = False) -> None:
    """先检查全部路径，再逐个无覆盖改名。中断后按源和目标摘要识别已执行部分。"""
    base = base_for(wb, key)
    ready = []
    for row in moves:
        name = row["source"]
        if row["target"] != f"已整理/{group(name)}/{name}" or name.split("/")[0] == "已整理":
            raise ValueError("清单无效。")
        a, b = checked(base, name), checked(base, row["target"])
        src, dst = (b, a) if reverse else (a, b)
        guard(wb, key, src)
        guard(wb, key, dst)
        if reverse and not src.exists() and dst.is_file() and fingerprint(dst) == row["sha256"]:
            continue
        if dst.exists() or not src.is_file() or fingerprint(src) != row["sha256"]:
            raise ValueError("文件已修改、移动或目标重名，已停止：" + name)
        ready.append((src, dst, row["sha256"]))
    for src, dst, expected in ready:
        dst.parent.mkdir(parents=True, exist_ok=True)
        if dst.resolve() != dst or dst.exists() or src.resolve() != src or fingerprint(src) != expected:
            raise ValueError("文件状态发生变化，请核对清单。")
        # Windows rename 在目标存在时拒绝覆盖，目录均在同一工作区。
        src.rename(dst)


def patch_text(name: str, before: str, after: str) -> str:
    """以行尾标记保留末行无换行的差异，便于用常规补丁工具审查。"""
    # 按 LF 分行，防止 Python 的 splitlines 把 U+2028 等普通源码字符误当作补丁换行。
    def lines_of(value: str) -> list[str]:
        return re.findall(r"[^\n]*\n|[^\n]+$", value)
    lines = difflib.unified_diff(lines_of(before), lines_of(after), "a/" + name, "b/" + name)
    return "".join(line if line.endswith("\n") else line + "\n\\ No newline at end of file\n" for line in lines)


def replacement(before: str, data: dict) -> str:
    """浏览器的选区以 UTF-16 计数，textarea 还会规范化换行。保留选区外原字节。"""
    text = before.replace("\r\n", "\n").replace("\r", "\n")
    raw = text.encode("utf-16-le")
    a, b = data["start"], data["end"]
    if type(a) is not int or type(b) is not int or not 0 <= a < b <= len(raw) // 2:
        raise ValueError("请先选中要修改的代码。")
    left = len(raw[:2*a].decode("utf-16-le"))
    right = len(raw[:2*b].decode("utf-16-le"))
    offsets = [m.start() for m in re.finditer(r"\r\n|[\s\S]", before)] + [len(before)]
    change = data["replacement"].replace("\r\n", "\n").replace("\r", "\n")
    if "\r\n" in before:
        change = change.replace("\n", "\r\n")
    return before[:offsets[left]] + change + before[offsets[right]:]


def code_plan(wb: Any, data: dict, read: Any) -> tuple[dict, dict, str]:
    """只进行静态检查，绝不导入或运行用户脚本。"""
    key, name = data["node"], data["file"]
    guard(wb, key, checked(base_for(wb, key), name))
    old = read(wb, dict(data, action="read"))
    if not old["rev"] or old["rev"] != data["rev"]:
        raise ValueError("文件已变化，请重新打开再审查。")
    after = replacement(old["content"], data)
    if after == old["content"] or len(after.encode()) > 512000:
        raise ValueError("请提供不同的替换内容，结果不能超过 500 KiB。")
    patch = patch_text(name, old["content"], after)
    check = "未运行项目测试。"
    try:
        if name.lower().endswith(".py"):
            compile(after, "preview.py", "exec", dont_inherit=True)
            check = "Python 语法检查通过。未运行项目测试。"
        elif name.lower().endswith(".json"):
            json.loads(after)
            check = "JSON 解析通过。未运行项目测试。"
    except (SyntaxError, ValueError, OverflowError, RecursionError) as exc:
        raise ValueError("静态检查失败，请修改后再提交。" + str(exc)[:150]) from None
    report = (f"# {TEMPLATES['code'][0]} · 静态测试报告\n\n文件 {name}\n\n"
              f"通过 UTF-8、大小、基线版本与选区边界检查。\n\n{check}\n")
    meta = dict(node=key, file=name, before=old["rev"], after=digest(after.encode()))
    return meta, {"changes.patch": patch, "report.md": report}, after
