"""
整体快照：`snapshots/<stamp>/` 的生成与读取（契约 §6）。

所属层：领域层（versioning）。
上游调用者：rollback（回滚前拍快照）、activate（启用前拍快照）、cli、selfcheck。
下游依赖：store、ledger、scope、shared.hashing / atomic_io。

为什么快照要单独一个文件：store.py 已经负责 versions/current/blob，再加快照就超 400 行（CODE-STANDARD R1），
而「快照」本身就是一个独立名词（R3），所以拆出来。
"""

from __future__ import annotations

import json
import shutil
from datetime import datetime, timezone
from pathlib import Path

from vivian_agent.shared.atomic_io import write_json_atomic
from vivian_agent.shared.hashing import sha256_file
from vivian_agent.versioning import store
from vivian_agent.versioning.contract import SnapshotInfo
from vivian_agent.versioning.ledger import append_entry
from vivian_agent.versioning.scope import list_tracked

MANIFEST_NAME = "MANIFEST-sha256.tsv"


def _utc_stamp(now: datetime | None = None) -> str:
    """生成 `YYYYMMDD-HHMMSS`（UTC）形式的快照戳。"""
    moment = now or datetime.now(timezone.utc)
    return moment.strftime("%Y%m%d-%H%M%S")


def allocate_stamp(layout: store.StoreLayout, *, now: datetime | None = None) -> str:
    """
    分配一个不与既有目录冲突的快照戳（同秒连拍自动加 `-02`、`-03`）。

    参数：
        layout: 版本库路径。
        now: 可注入时间（测试用）。

    返回：
        唯一快照戳。
    """
    base = _utc_stamp(now)
    if not (layout.snapshots_dir / base).exists():
        return base
    for index in range(2, 1000):
        candidate = f"{base}-{index:02d}"
        if not (layout.snapshots_dir / candidate).exists():
            return candidate
    raise RuntimeError("无法分配唯一快照戳（同一秒内快照过多）")


def take_snapshot(
    layout: store.StoreLayout,
    *,
    label: str | None = None,
    stamp: str | None = None,
    actor: str = "curator",
) -> SnapshotInfo:
    """
    对受管树拍一次**整体快照**。

    参数：
        layout: 版本库 + 受管树路径。
        label: 人类可读标签（例如 `pre-rollback-e...`）。
        stamp: 可注入快照戳；缺省自动分配。
        actor: 谁拍的。

    返回：
        `SnapshotInfo`。

    落盘内容（契约 §6）：
        `MANIFEST-sha256.tsv`：3 列 TAB、无表头、sha256 **大写**、含字节数、反斜杠路径；
        `files/<相对路径>`：内容副本；
        `snapshot.json`：元数据。
    """
    store.ensure_layout(layout)
    actual_stamp = stamp or allocate_stamp(layout)
    snapshot_dir = layout.snapshots_dir / actual_stamp
    if snapshot_dir.exists():
        raise FileExistsError(f"快照已存在: {actual_stamp}")
    files_root = snapshot_dir / "files"
    files_root.mkdir(parents=True, exist_ok=True)
    rows: list[str] = []
    for relative in list_tracked(layout.managed):
        source = layout.managed / Path(relative)
        digest = sha256_file(source)
        size = source.stat().st_size
        target = files_root / Path(relative)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, target)
        # 3 列：大写 sha256 / 字节数 / 反斜杠路径（对齐 D:\_snapshots 的实测形状）
        rows.append(f"{digest.upper()}\t{size}\t{relative.replace('/', chr(92))}")
    (snapshot_dir / MANIFEST_NAME).write_text("\n".join(rows) + ("\n" if rows else ""), encoding="utf-8")
    info = SnapshotInfo(
        stamp=actual_stamp,
        label=label,
        createdAt=datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z"),
        treeRoot=str(layout.managed),
        fileCount=len(rows),
    )
    write_json_atomic(snapshot_dir / "snapshot.json", info.to_dict())
    append_entry(
        layout.ledger_file,
        action="snapshot",
        actor=actor,
        target_version=store.read_current(layout),
        files=[],
        evidence={"stamp": actual_stamp, "fileCount": len(rows), "label": label},
    )
    return info


def list_snapshots(layout: store.StoreLayout) -> list[SnapshotInfo]:
    """
    列出全部快照（新的在前）。

    参数：
        layout: 版本库路径。

    返回：
        `SnapshotInfo` 列表。
    """
    if not layout.snapshots_dir.is_dir():
        return []
    infos: list[SnapshotInfo] = []
    for entry in sorted(layout.snapshots_dir.iterdir(), reverse=True):
        meta = entry / "snapshot.json"
        if not entry.is_dir() or not meta.exists():
            continue
        raw = json.loads(meta.read_text(encoding="utf-8"))
        infos.append(
            SnapshotInfo(
                stamp=str(raw.get("stamp", entry.name)),
                label=raw.get("label"),
                createdAt=str(raw.get("createdAt", "")),
                treeRoot=str(raw.get("treeRoot", "")),
                fileCount=int(raw.get("fileCount", 0)),
            )
        )
    return infos


def read_manifest_rows(snapshot_dir: Path) -> list[tuple[str, int, str]]:
    """
    读快照清单，返回 `[(sha256小写, 字节数, POSIX 相对路径)]`。

    参数：
        snapshot_dir: 快照目录。

    返回：
        三元组列表；清单里的反斜杠路径统一转成 POSIX 供内部使用。
    """
    manifest = snapshot_dir / MANIFEST_NAME
    if not manifest.exists():
        return []
    rows: list[tuple[str, int, str]] = []
    for line in manifest.read_text(encoding="utf-8").split("\n"):
        if not line.strip():
            continue
        columns = line.split("\t")
        if len(columns) < 3:
            continue
        rows.append((columns[0].lower(), int(columns[1]), columns[2].replace("\\", "/")))
    return rows
