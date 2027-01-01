"""
变更账本（`archive/ledger.jsonl`）：append-only 的审计日志。

所属层：领域层（versioning）。
上游调用者：store / versions / rollback / activate / verify。
下游依赖：`shared.atomic_io`（追加写用二进制追加，不用原子替换）。

为什么是 append-only：账本是**历史**。允许改写就等于允许抹掉事故痕迹。
坏行不丢弃而是标 `__unparsable__<i>`：宁可报告「这行坏了」，也不能静默少一段历史。
"""

from __future__ import annotations

import json
import random
import string
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from vivian_agent.shared.errors import FusionError
from vivian_agent.versioning.contract import ACTORS, LEDGER_ACTIONS


class LedgerInvalid(FusionError):
    """账本记录不合约（未知 action / 未知 actor / 缺字段）。"""


def _utc_now() -> str:
    """返回 ISO8601 UTC 时间串（账本 ts 统一用它，避免本地时区污染顺序证据）。"""
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def new_entry_id(now: datetime | None = None, sequence: int = 1) -> str:
    """
    生成账本条目 id：`e<YYYYMMDDHHMMSS>-<6hex>-<3位序号>`（契约 §5）。

    参数：
        now: 可注入时间（测试用）；缺省取当前 UTC。
        sequence: 同一进程内的序号，避免同秒碰撞。

    返回：
        形如 `e20261017123001-a1b2c3-001` 的字符串。
    """
    stamp = (now or datetime.now(timezone.utc)).strftime("%Y%m%d%H%M%S")
    rand = "".join(random.choices(string.hexdigits.lower()[:16], k=6))
    return f"e{stamp}-{rand}-{sequence:03d}"


@dataclass(frozen=True)
class LedgerEntry:
    """一条账本记录（契约 §5 的 8 个字段，一个不多一个不少）。"""

    entry_id: str
    ts: str
    actor: str
    action: str
    target_version: str | None
    files: tuple[dict[str, Any], ...]
    evidence: dict[str, Any] | None
    reversible: bool

    def to_dict(self) -> dict[str, Any]:
        """转成要写进 JSONL 的字典（字段名是契约的一部分）。"""
        return {
            "entry_id": self.entry_id,
            "ts": self.ts,
            "actor": self.actor,
            "action": self.action,
            "target_version": self.target_version,
            "files": list(self.files),
            "evidence": self.evidence,
            "reversible": self.reversible,
        }


def append_entry(
    ledger_file: Path,
    *,
    action: str,
    actor: str = "curator",
    target_version: str | None = None,
    files: list[dict[str, Any]] | None = None,
    evidence: dict[str, Any] | None = None,
    reversible: bool = True,
    entry_id: str | None = None,
) -> LedgerEntry:
    """
    追加一条账本记录（**只追加，永不改写既有行**）。

    参数：
        ledger_file: 账本文件路径（不存在则创建）。
        action: 必须是 `contract.LEDGER_ACTIONS` 里的值。
        actor: 必须是 `contract.ACTORS` 里的值。
        target_version: 关联版本 id，可为 None。
        files: `[{path, before_sha256, after_sha256}]`；没有文件改动时传空列表。
        evidence: 自由结构证据（哈希 / stamp / 替换结果）。
        reversible: 该记录是否可被回滚。
        entry_id: 可注入（测试用）；缺省自动生成。

    返回：
        刚写入的 `LedgerEntry`。

    异常：
        LedgerInvalid: action / actor 不在枚举里。
    """
    if action not in LEDGER_ACTIONS:
        raise LedgerInvalid(f"未知 action: {action!r}（允许: {LEDGER_ACTIONS}）")
    if actor not in ACTORS:
        raise LedgerInvalid(f"未知 actor: {actor!r}（允许: {ACTORS}）")
    entry = LedgerEntry(
        entry_id=entry_id or new_entry_id(),
        ts=_utc_now(),
        actor=actor,
        action=action,
        target_version=target_version,
        files=tuple(files or ()),
        evidence=evidence,
        reversible=reversible,
    )
    ledger_file.parent.mkdir(parents=True, exist_ok=True)
    # 追加写：用 'a' 模式一次写一行 JSON，天然并发安全（O_APPEND 语义）。
    with ledger_file.open("a", encoding="utf-8", newline="\n") as handle:
        handle.write(json.dumps(entry.to_dict(), ensure_ascii=False) + "\n")
    return entry


def read_entries(ledger_file: Path) -> list[dict[str, Any]]:
    """
    读出全部账本记录；坏行标 `__unparsable__<i>` 并原样保留（契约 §5）。

    参数：
        ledger_file: 账本文件路径（不存在 ⇒ 返回空列表）。

    返回：
        记录字典列表（按文件顺序 = 时间顺序）。
    """
    if not ledger_file.exists():
        return []
    raw_lines = ledger_file.read_text(encoding="utf-8").split("\n")
    records: list[dict[str, Any]] = []
    for index, line in enumerate(raw_lines):
        if not line.strip():
            continue
        try:
            records.append(json.loads(line))
        except json.JSONDecodeError as error:
            records.append({"entry_id": f"__unparsable__{index}", "parseError": str(error), "raw": line})
    return records


def find_entry(ledger_file: Path, entry_id: str) -> dict[str, Any] | None:
    """
    按 entry_id 查一条账本记录。

    参数：
        ledger_file: 账本文件路径。
        entry_id: 目标条目 id。

    返回：
        记录字典；找不到返回 None。
    """
    for record in read_entries(ledger_file):
        if record.get("entry_id") == entry_id:
            return record
    return None
