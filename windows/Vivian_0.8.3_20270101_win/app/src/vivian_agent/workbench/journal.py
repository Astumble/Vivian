"""本机节点执行日志，不调用模型。"""
from contextvars import ContextVar
import json
from pathlib import Path
import re
import threading
import time
from uuid import uuid4
from vivian_agent.workbench.contract import valid_note_id

current = ContextVar("journal", default=None)
_lock = threading.RLock()
_private = re.compile(r"(?i)^(api[-_]?key|authorization|cookie|password|token|secret|access_token|"
                      r"refresh_token|reasoning(_content)?|thinking|chain_of_thought|system_prompt)$")
_secret = re.compile(r"""(?i)\b(?:bearer\s+|sk-|(?:api[-_]?key|password|secret|token|authorization)["']?\s*[:=]\s*["']?(?:bearer\s+)?)[^\s"',}]+""")


def clean(value: object, depth: int = 0) -> object:
    """对详情限长并过滤常见敏感字段。"""
    if depth > 5:
        return "…"
    if isinstance(value, dict):
        return {str(k)[:100]: clean(v, depth + 1) for k, v in list(value.items())[:40]
                if not _private.match(str(k))}
    if isinstance(value, (list, tuple)):
        return [clean(v, depth + 1) for v in value[:40]]
    if value is None or isinstance(value, (bool, int)):
        return value
    text = _secret.sub("[已隐藏]", str(value))
    return text[:4096] + ("…" if len(text) > 4096 else "")


def _file(root: Path, node: str) -> Path:
    if not valid_note_id(node):
        raise ValueError("无效节点")
    path = root.resolve() / "activity" / (node + ".jsonl")
    if path.resolve() != path or (path.exists() and (not path.is_file() or path.stat().st_nlink != 1)):
        raise ValueError("记录文件路径无效")
    return path


class Journal:
    """一个实例对应一次实际运行。"""

    def __init__(self, root: Path, node: str, run: str = "") -> None:
        self.root, self.node, self.run = root, node, run or uuid4().hex

    def __call__(self, kind: str, **data: object) -> None:
        row = dict(run=self.run, at=time.time_ns() // 1000000, type=kind)
        for key, value in data.items():
            item = clean(value)
            raw = json.dumps(item, ensure_ascii=False)
            row[key] = item if len(raw) <= 5000 else raw[:5000] + "…"
        line = json.dumps(row, ensure_ascii=False).encode("utf8", "replace") + b"\n"
        with _lock:
            path = _file(self.root, self.node)
            path.parent.mkdir(exist_ok=True)
            with path.open("ab") as stream:
                stream.write(line)


def page(root: Path, node: str, before: int = 0, known: int = -1) -> dict:
    """按文件偏移向前分页。"""
    with _lock:
        path = _file(root, node)
        size = path.stat().st_size if path.exists() else 0
        if known == size and not before:
            return dict(unchanged=True)
        end = min(size, max(0, before)) if before else size
        if not end:
            return dict(rows=[], before=0, size=size)
        start = max(0, end - 768 * 1024)
        with path.open("rb") as stream:
            stream.seek(start)
            lines = stream.read(end - start).splitlines(keepends=True)
    if start:
        lines = lines[1:]
    rows, damaged = [], 0
    for line in lines[-300:]:
        end -= len(line)
        try:
            row = json.loads(line)
            if isinstance(row, dict) and all(k in row for k in ("type", "at", "run")):
                rows.append(row)
            else:
                damaged += 1
        except (UnicodeError, ValueError):
            damaged += 1
    return dict(rows=rows, before=end if lines else 0, size=size, damaged=damaged)


def observed(adapter, request, zones, meta, invoke) -> dict:
    """同步单回合和串行下游共用。"""
    journal = Journal(zones.root, meta["id"], request.run_id)
    token = current.set(journal)
    prompt = request.text.rsplit("# 用户这次说\n\n", 1)[-1]
    try:
        journal("start", agent=getattr(adapter, "label", type(adapter).__name__), prompt=prompt)
        result = invoke()
        journal("finish", status="completed" if result.get("ok") else "failed",
                error=result.get("error", ""), model=result.get("model", ""), usage=result.get("usage", {}))
        return result
    except Exception as exc:
        journal("finish", status="failed", error=type(exc).__name__)
        raise
    finally:
        current.reset(token)
