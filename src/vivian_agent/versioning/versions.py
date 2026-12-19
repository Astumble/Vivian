"""
版本生命周期：创建 / 列出 / 删除 / pin。

所属层：领域层（versioning）。
上游调用者：cli、selfcheck、M4 的候选生成。
下游依赖：store（落盘）、ledger（记账）、scope（范围）、shared.hashing。

为什么「创建」要放在这里而不是 store：
store 只管「怎么落盘」，创建版本是**业务动作**（先存旧再上新、禁止覆盖、要记账）。
"""

from __future__ import annotations

import shutil
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from vivian_agent.shared.errors import (
    CurrentVersionInUse,
    PinnedVersion,
    VersionExists,
    VersionNotFound,
)
from vivian_agent.shared.hashing import tree_digest
from vivian_agent.versioning import store
from vivian_agent.versioning.contract import FileRecord, Manifest, VersionInfo
from vivian_agent.versioning.ledger import append_entry
from vivian_agent.versioning.scope import list_tracked


def _utc_now() -> str:
    """当前 UTC 时间（ISO8601，带 Z）。"""
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def create_version(
    layout: store.StoreLayout,
    version_id: str,
    *,
    source: str = "unknown",
    parent: str | None = None,
    tests: dict[str, Any] | None = None,
    note: str | None = None,
    pinned: bool = False,
    actor: str = "curator",
) -> Manifest:
    """
    把受管树的**当前状态**归档成一个新版本（先落盘、后记账）。

    参数：
        layout: 版本库 + 受管树路径。
        version_id: 新版本 id（约定 `NNNN-<slug>`）。
        source: 来源标签（baseline / agent-candidate / user / ...）。
        parent: 父版本 id（变体分支靠它表达）；根版本传 None。
        tests: 测试结果对象（M4 门禁读它）。
        note: 人类可读备注。
        pinned: True ⇒ 之后不可删除。
        actor: 谁做的（curator / agent / user）。

    返回：
        写好的 `Manifest`。

    异常：
        VersionExists: id 已被占用（禁止原地覆盖旧版本）。

    为什么先复制文件、写 manifest，最后才记账：
        如果先记账再落盘，崩溃后会留下「账本里有、磁盘上没有」的记录，
        回滚就会指向不存在的内容（契约 §5.3 / M2 §3.3 缺陷 3 的教训）。
    """
    if layout.manifest_file(version_id).exists():
        raise VersionExists(f"版本 id 已被占用: {version_id}")
    store.ensure_layout(layout)
    records = _archive_tree(layout, version_id)
    manifest = Manifest(
        id=version_id,
        source=source,
        parent=parent,
        createdAt=_utc_now(),
        contentHash=tree_digest((record.path, record.sha256) for record in records),
        fileCount=len(records),
        files=tuple(records),
        tests=tests,
        pinned=pinned,
        note=note,
    )
    store.write_manifest(layout, manifest)
    _record_creation(layout, manifest, actor)
    return manifest


def list_versions(layout: store.StoreLayout) -> list[VersionInfo]:
    """
    列出全部版本（含来源 / 父版本 / 时间 / 树哈希 / 测试 / pinned / 是否生效）。

    参数：
        layout: 版本库路径。

    返回：
        `VersionInfo` 列表，按 id 升序。
    """
    current = store.read_current(layout)
    infos: list[VersionInfo] = []
    for version_id in store.list_version_ids(layout):
        manifest = store.read_manifest(layout, version_id)
        if manifest is None:
            continue
        infos.append(
            VersionInfo(
                id=manifest.id,
                source=manifest.source,
                parent=manifest.parent,
                createdAt=manifest.createdAt,
                contentHash=manifest.contentHash,
                fileCount=manifest.fileCount,
                tests=manifest.tests,
                pinned=manifest.pinned,
                note=manifest.note,
                active=(current == manifest.id),
            )
        )
    return infos


def delete_version(layout: store.StoreLayout, version_id: str, *, actor: str = "user") -> Manifest:
    """
    删除一个版本目录（**归档而非销毁**：blob 永不因删除而消失）。

    参数：
        layout: 版本库路径。
        version_id: 要删除的版本 id。
        actor: 谁删的。

    返回：
        被删除版本的 manifest（供报告引用内容哈希）。

    异常：
        VersionNotFound: 版本不存在。
        CurrentVersionInUse: 目标正是当前生效版本（删除会影响服务，拒绝）。
        PinnedVersion: 目标被 pin 保护（只能归档，不能删）。
    """
    manifest = store.read_manifest(layout, version_id)
    if manifest is None:
        raise VersionNotFound(f"版本不存在: {version_id}")
    if store.read_current(layout) == version_id:
        raise CurrentVersionInUse(f"拒绝删除当前生效版本: {version_id}（请先切走）")
    if manifest.pinned:
        raise PinnedVersion(f"拒绝删除 pin 保护的版本: {version_id}")
    shutil.rmtree(layout.version_dir(version_id))
    append_entry(
        layout.ledger_file,
        action="delete-version",
        actor=actor,
        target_version=version_id,
        files=[],
        evidence={"contentHash": manifest.contentHash, "blobsRetained": True},
        reversible=False,
    )
    return manifest


def set_pinned(layout: store.StoreLayout, version_id: str, pinned: bool, *, actor: str = "user") -> Manifest:
    """
    翻转某个版本的 pin 状态（契约 §2.2 里唯一允许的 manifest 原地更新）。

    参数：
        layout: 版本库路径。
        version_id: 目标版本。
        pinned: True = 保护（不可删）。
        actor: 谁改的。

    返回：
        更新后的 `Manifest`。

    异常：
        VersionNotFound: 版本不存在。
    """
    manifest = store.read_manifest(layout, version_id)
    if manifest is None:
        raise VersionNotFound(f"版本不存在: {version_id}")
    updated = Manifest(
        id=manifest.id,
        source=manifest.source,
        parent=manifest.parent,
        createdAt=manifest.createdAt,
        contentHash=manifest.contentHash,
        fileCount=manifest.fileCount,
        files=manifest.files,
        tests=manifest.tests,
        pinned=pinned,
        note=manifest.note,
    )
    store.write_manifest(layout, updated)
    append_entry(
        layout.ledger_file,
        action="pin-version" if pinned else "unpin-version",
        actor=actor,
        target_version=version_id,
        files=[],
        evidence={"pinned": pinned},
    )
    return updated


def _archive_tree(layout: store.StoreLayout, version_id: str) -> list[FileRecord]:
    records: list[FileRecord] = []
    tree_root = layout.version_tree(version_id)
    for relative in list_tracked(layout.managed):
        source_file = layout.managed / Path(relative)
        digest = store.put_blob(layout, source_file)
        target = tree_root / Path(relative)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source_file, target)
        records.append(
            FileRecord(
                path=relative,
                sha256=digest,
                bytes=source_file.stat().st_size,
                blob=digest,
            )
        )
    return records


def _record_creation(layout, manifest, actor):
    append_entry(
        layout.ledger_file,
        action="create-version",
        actor=actor,
        target_version=manifest.id,
        files=[
            {"path": record.path, "before_sha256": None, "after_sha256": record.sha256}
            for record in manifest.files
        ],
        evidence={"contentHash": manifest.contentHash, "source": manifest.source, "parent": manifest.parent},
    )
