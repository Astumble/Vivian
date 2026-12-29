"""
回滚编排：单次精确回滚 + 整体回滚（含清除快照外的受管文件）。

所属层：领域层（versioning）。
上游调用者：cli、selfcheck；M4 的失败恢复也会用。
下游依赖：store、snapshots、ledger、scope、shared.hashing。

两条轨道缺一不可（PROMPT-SPEC §3.3）：
  (a) 按 entry_id 只还原那一次改动碰过的文件；
  (b) 按快照恢复整棵树 —— **必须删除快照里没有的受管文件**，否则不叫回滚。
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from vivian_agent.shared.errors import SnapshotNotFound, VersionNotFound
from vivian_agent.shared.hashing import sha256_file
from vivian_agent.versioning import snapshots, store
from vivian_agent.versioning.contract import RestoreResult
from vivian_agent.versioning.ledger import append_entry, find_entry
from vivian_agent.versioning.scope import list_tracked


def revert_entry(layout: store.StoreLayout, entry_id: str, *, dry_run: bool = False) -> dict[str, Any]:
    """
    (a) 单次精确回滚：只还原该账本条目标注的文件。

    参数：
        layout: 版本库路径。
        entry_id: 账本条目 id。
        dry_run: 只算计划、不落盘。

    返回：
        `{ok, plan, applied, entry, problems}`。

    异常：
        VersionNotFound: 条目不存在。

    关键不变式（契约 §5.2）：
        执行每个还原步骤**之前**，先把「将被覆盖的当前内容」存进 blob 库，
        这样本次回滚自己也会留下可回滚的 before 内容 —— 回滚本身可逆。
    """
    entry = find_entry(layout.ledger_file, entry_id)
    if entry is None:
        raise VersionNotFound(f"账本条目不存在: {entry_id}")
    files: list[dict[str, Any]] = list(entry.get("files") or [])
    if not files:
        return {"ok": False, "reason": "该条目没有记录任何文件，无从精确回滚", "plan": [], "applied": [], "entry": entry}
    plan, problems = _revert_plan(layout, files)
    if problems:
        return {"ok": False, "reason": "缺少 blob，整次拒绝（不做部分回滚）", "problems": problems, "plan": plan, "applied": [], "entry": entry}
    if dry_run:
        return {"ok": True, "dryRun": True, "plan": plan, "applied": [], "entry": entry}
    applied = _apply_revert(layout, plan)
    append_entry(
        layout.ledger_file,
        action="revert-entry",
        actor="curator",
        target_version=entry.get("target_version"),
        files=[
            {"path": item["path"], "before_sha256": item.get("after_sha256"), "after_sha256": item.get("before_sha256")}
            for item in files
        ],
        evidence={"reverted_entry": entry_id, "applied": applied},
    )
    return {"ok": True, "plan": plan, "applied": applied, "entry": entry}


def restore_snapshot(
    layout: store.StoreLayout,
    stamp: str,
    *,
    purge_extras: bool = True,
    tree_root: Path | None = None,
) -> RestoreResult:
    """
    (b) 整体回滚：按快照把整棵树恢复成快照那一刻的状态。

    参数：
        layout: 版本库路径。
        stamp: 快照戳。
        purge_extras: True（默认）⇒ 删除「快照里没有、树里存在」的受管文件。
        tree_root: 恢复到哪（缺省 = `layout.managed`）。

    返回：
        `RestoreResult`（恢复数 / 清除列表 / 不符项）。

    异常：
        SnapshotNotFound: 快照不存在。

    为什么必须 purge（M2 实测缺陷 2）：
        只覆盖匹配路径的快照**不是回滚**：多出来的文件仍在，整树哈希就对不上。
    """
    snapshot_dir = layout.snapshots_dir / stamp
    if not snapshot_dir.is_dir():
        raise SnapshotNotFound(f"快照不存在: {stamp}")
    target = tree_root or layout.managed
    rows = snapshots.read_manifest_rows(snapshot_dir)
    if not rows:
        return RestoreResult(ok=False, stamp=stamp, restored=0, mismatches=({"path": "<manifest>", "issue": "empty-or-missing"},))
    files_root = snapshot_dir / "files"
    restored, mismatches = _restore_files(target, files_root, rows)
    expected_paths = {relative for _, _, relative in rows}
    purged: list[str] = []
    if purge_extras:
        for relative in list_tracked(target):
            if relative in expected_paths:
                continue
            (target / Path(relative)).unlink(missing_ok=True)
            purged.append(relative)
    append_entry(
        layout.ledger_file,
        action="restore-snapshot",
        actor="curator",
        target_version=store.read_current(layout),
        files=[],
        evidence={"stamp": stamp, "restored": restored, "purged": purged, "mismatches": len(mismatches)},
    )
    return RestoreResult(
        ok=not mismatches,
        stamp=stamp,
        restored=restored,
        purged=tuple(purged),
        mismatches=tuple(mismatches),
    )


def _revert_plan(layout, files):
    plan: list[dict[str, Any]] = []
    problems: list[dict[str, Any]] = []
    for item in files:
        destination = layout.managed / Path(item["path"])
        before = item.get("before_sha256")
        if before is None:
            plan.append({"path": item["path"], "op": "delete", "destination": str(destination)})
            continue
        if not store.has_blob(layout, before):
            problems.append({"path": item["path"], "issue": f"缺少 before_sha256 的 blob: {before}"})
            continue
        plan.append({"path": item["path"], "op": "restore", "destination": str(destination), "sha256": before})
    return plan, problems


def _apply_revert(layout, plan):
    applied: list[dict[str, Any]] = []
    for step in plan:
        destination = Path(step["destination"])
        if destination.is_file():
            store.put_blob(layout, destination)  # 先留证：即将被覆盖的内容
        if step["op"] == "delete":
            destination.unlink(missing_ok=True)
            applied.append({"path": step["path"], "op": "delete"})
            continue
        store.restore_blob(layout, step["sha256"], destination)
        applied.append({"path": step["path"], "op": "restore", "sha256": step["sha256"]})
    return applied


def _restore_files(target, files_root, rows):
    mismatches: list[dict[str, Any]] = []
    restored = 0
    for digest, _size, relative in rows:
        source = files_root / Path(relative)
        destination = target / Path(relative)
        if not source.is_file():
            mismatches.append({"path": relative, "issue": "missing-in-snapshot"})
            continue
        destination.parent.mkdir(parents=True, exist_ok=True)
        # 用 blob 库做中转不合适（快照自带副本）；这里先复制再校验
        import shutil

        shutil.copyfile(source, destination)
        actual = sha256_file(destination)
        if actual != digest:
            mismatches.append({"path": relative, "issue": "hash-mismatch", "expected": digest, "actual": actual})
        else:
            restored += 1
    return restored, mismatches
