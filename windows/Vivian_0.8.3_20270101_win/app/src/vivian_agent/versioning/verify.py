"""
自校验：版本存档、受管树、回滚路径三类检查（契约 §2.2 / §5.2）。

所属层：领域层（versioning）。
上游调用者：activate（启用前）、rollback（回滚后）、cli、selfcheck。
下游依赖：store、scope、ledger、shared.hashing。

为什么校验必须独立成文件：它同时是**运行时门禁**（启用前必须过）和**证据来源**
（报告里贴的就是这里的输出）。混进 store/rollback 会让「谁在检查」变得说不清。
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from vivian_agent.shared.errors import RollbackPathUnavailable, VersionNotFound
from vivian_agent.shared.hashing import sha256_file, tree_digest
from vivian_agent.versioning import store
from vivian_agent.versioning.ledger import read_entries
from vivian_agent.versioning.scope import list_tracked


def verify_version(layout: store.StoreLayout, version_id: str) -> list[dict[str, Any]]:
    """
    校验一个版本的存档：逐文件哈希 + 树哈希是否与 manifest 一致。

    参数：
        layout: 版本库路径。
        version_id: 目标版本。

    返回：
        问题列表；**空列表 = 通过**。

    异常：
        VersionNotFound: 版本不存在。

    为什么要重算树哈希：单文件都对不代表目录对（可能多出文件）。
    """
    manifest = store.read_manifest(layout, version_id)
    if manifest is None:
        raise VersionNotFound(f"版本不存在: {version_id}")
    tree_root = layout.version_tree(version_id)
    problems: list[dict[str, Any]] = []
    for record in manifest.files:
        file_path = tree_root / Path(record.path)
        if not file_path.is_file():
            problems.append({"path": record.path, "issue": "missing"})
            continue
        actual = sha256_file(file_path)
        if actual != record.sha256:
            problems.append({"path": record.path, "issue": "hash-mismatch", "expected": record.sha256, "actual": actual})
    actual_tree = tree_digest(
        (relative, sha256_file(tree_root / Path(relative))) for relative in list_tracked(tree_root)
    )
    if actual_tree != manifest.contentHash:
        problems.append({"path": "<tree>", "issue": "tree-hash-mismatch", "expected": manifest.contentHash, "actual": actual_tree})
    return problems


def verify_tree_against_version(
    layout: store.StoreLayout,
    version_id: str,
    tree_root: Path | None = None,
) -> list[dict[str, Any]]:
    """
    校验**受管树当前状态**是否等于某个版本（切版本后必须过）。

    参数：
        layout: 版本库路径。
        version_id: 目标版本。
        tree_root: 要比对的树（缺省 = `layout.managed`）。

    返回：
        问题列表；空 = 一致。
    """
    target = tree_root or layout.managed
    manifest = store.read_manifest(layout, version_id)
    if manifest is None:
        raise VersionNotFound(f"版本不存在: {version_id}")
    problems: list[dict[str, Any]] = []
    for record in manifest.files:
        file_path = target / Path(record.path)
        if not file_path.is_file():
            problems.append({"path": record.path, "issue": "missing"})
            continue
        actual = sha256_file(file_path)
        if actual != record.sha256:
            problems.append({"path": record.path, "issue": "hash-mismatch", "expected": record.sha256, "actual": actual})
    actual_tree = tree_digest(
        (relative, sha256_file(target / Path(relative))) for relative in list_tracked(target)
    )
    if actual_tree != manifest.contentHash:
        problems.append({"path": "<tree>", "issue": "tree-hash-mismatch", "expected": manifest.contentHash, "actual": actual_tree})
    return problems


def rollback_path_checks(layout: store.StoreLayout) -> list[dict[str, Any]]:
    """
    证明「回滚路径可用」的一组检查（PROMPT-SPEC §3.3：回滚必须先于启用验证）。

    参数：
        layout: 版本库路径。

    返回：
        `[{name, ok, detail}]` 列表。
    """
    current = store.read_current(layout)
    checks: list[dict[str, Any]] = [{"name": "current-is-set", "ok": current is not None, "detail": current}]
    if current is not None:
        version_problems = verify_version(layout, current)
        checks.append({"name": "active-version-integrity-ok", "ok": not version_problems, "detail": version_problems})
    blob_count = len(list(layout.blobs_dir.iterdir())) if layout.blobs_dir.is_dir() else 0
    checks.append({"name": "blob-store-nonempty", "ok": blob_count > 0, "detail": {"blobs": blob_count}})
    entries = read_entries(layout.ledger_file)
    checks.append({"name": "ledger-readable", "ok": True, "detail": {"entries": len(entries)}})
    missing: list[dict[str, Any]] = []
    for entry in entries:
        for item in entry.get("files", []) or []:
            before = item.get("before_sha256")
            if before and not store.has_blob(layout, before):
                missing.append({"entry": entry.get("entry_id"), "path": item.get("path"), "sha": before})
    checks.append({"name": "all-revert-critical-blobs-present", "ok": not missing, "detail": missing or "all present"})
    snapshot_count = len([p for p in layout.snapshots_dir.iterdir()]) if layout.snapshots_dir.is_dir() else 0
    checks.append({"name": "snapshot-exists", "ok": snapshot_count > 0, "detail": {"snapshots": snapshot_count}})
    return checks


def assert_rollback_path(layout: store.StoreLayout) -> list[dict[str, Any]]:
    """
    回滚路径检查不通过就抛错（启用前的硬门禁）。

    参数：
        layout: 版本库路径。

    返回：
        检查列表（全部通过才会返回）。

    异常：
        RollbackPathUnavailable: 任一项不通过。
    """
    checks = rollback_path_checks(layout)
    failed = [check for check in checks if not check["ok"]]
    if failed:
        raise RollbackPathUnavailable(f"回滚路径不可用: {[item['name'] for item in failed]}")
    return checks
