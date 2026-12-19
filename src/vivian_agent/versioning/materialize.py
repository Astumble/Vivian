"""
materialize：把某个版本的 tree 落成一个独立目录（供 M4「实验分支隔离试跑」）。

所属层：领域层（versioning）。
上游调用者：cli、M4（05-selfbuild-plan 第 8.4 节）。
下游依赖：store、shared.hashing、shared.errors。

为什么要有它（05 第 8.4 节）：
  M4 要在「主实例继续服务」的同时，把候选版本拉到一个 experiments/exp-NN 目录里
  独立跑（独立 RAVEN_HOME / 端口 / workspace / current 指针）。本层只负责
  「能落成一棵可运行的树」；跑起来是 M4 的事。

三道安全边界（都写在代码里，不靠调用方自觉）：
  1. 只复制 manifest 里登记的文件 ⇒ .venv / .raven-home / .fusion-store / node_modules
     这些根本没有登记，因此不可能被带进实验目录；
  2. 目标目录不得落在受管树或版本库内部（否则「复制自己」会把版本库撑爆）；
  3. 不启动任何进程、不联网、不写版本库（除读 manifest/tree 外零副作用）。

先写 .partial 临时目录、校验通过后再整体改名：
  这样失败时不会留下一个「看起来能用、其实缺文件」的实验目录。
"""

from __future__ import annotations

import json
import os
import shutil
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from vivian_agent.shared.errors import FusionError, VersionNotFound
from vivian_agent.shared.hashing import sha256_file, tree_digest
from vivian_agent.versioning import store

# materialize 出来的目录里放一个标记文件：证明「这个目录是本层生成的」。
# 有了它，force 才敢覆盖（否则可能误删用户自己的目录）。
MARKER_NAME = ".materialized.json"

# 这些名字永远不可能出现在 manifest 里（scope 已排除）；列出来只为让报告自解释。
NEVER_COPIED = (
    ".venv",
    ".raven-home",
    ".fusion-store",
    ".git",
    "__pycache__",
    "node_modules",
)


class MaterializeRefused(FusionError):
    """拒绝 materialize（目标不安全 / 已存在非本层目录 / 路径越界）。"""


def _utc_now() -> str:
    """当前 UTC 时间串（写进标记文件，便于事后核对是谁在哪一刻落盘的）。"""
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def _is_inside(child: Path, parent: Path) -> bool:
    """判断 child 是否在 parent 之内（两侧都先 resolve，避免 .. 与符号链接绕过）。"""
    try:
        child.resolve().relative_to(parent.resolve())
        return True
    except ValueError:
        return False


def _check_target(layout: store.StoreLayout, target: Path, *, force: bool) -> None:
    """
    校验目标目录是否允许落盘（不通过就抛 MaterializeRefused）。

    参数：
        layout: 版本库 + 受管树路径。
        target: 目标目录。
        force: 允许覆盖「本层以前生成过的目录」。

    异常：
        MaterializeRefused: 目标在受管树/版本库内、或已存在且不是本层生成的目录。

    为什么 force 也要看标记文件：
        否则一次手滑的 --force 就能把用户自己的目录删掉。只有带标记的旧产物才允许覆盖。
    """
    if _is_inside(target, layout.managed):
        raise MaterializeRefused(
            f"目标不能位于受管树内（会把版本内容复制进被版本化的树）: {target}"
        )
    if _is_inside(target, layout.root):
        raise MaterializeRefused(f"目标不能位于版本库内: {target}")
    if not target.exists():
        return
    if target.is_file():
        raise MaterializeRefused(f"目标已存在且是文件: {target}")
    if not list(target.iterdir()):
        return  # 空目录可以
    if not force:
        raise MaterializeRefused(
            f"目标目录非空: {target}（重跑请加 force；它只会覆盖本层生成过的目录）"
        )
    if not (target / MARKER_NAME).is_file():
        raise MaterializeRefused(
            f"目标目录非空且不是 materialize 生成的（缺 {MARKER_NAME}），拒绝覆盖: {target}"
        )


def materialize_version(
    layout: store.StoreLayout,
    version_id: str,
    target: Path,
    *,
    force: bool = False,
) -> dict[str, Any]:
    """
    把版本 version_id 的内容落成独立目录 target（只复制受管文件，不启动进程）。

    参数：
        layout: 版本库 + 受管树路径。
        version_id: 要落盘的版本 id。
        target: 目标目录（必须是空目录或不存在）。
        force: 允许重跑（只覆盖带 .materialized.json 标记的目录）。

    返回：
        {ok, versionId, target, fileCount, contentHash, actualTreeHash, marker, neverCopied}。

    异常：
        VersionNotFound: 版本不存在。
        MaterializeRefused: 目标路径不安全 / 已存在非本层目录。
        FusionError: 复制后逐文件或整树哈希不符（存档损坏）。

    为什么复制完还要逐文件校验：
        实验目录一旦「缺一个文件但看起来正常」，M4 的试跑结论就是假阳性 —— 宁可当场失败。
    """
    manifest = store.read_manifest(layout, version_id)
    if manifest is None:
        raise VersionNotFound(f"版本不存在: {version_id}")
    _check_target(layout, target, force=force)

    # 先写到同级的 .partial 目录：校验通过后再整体 rename，失败时目标目录根本不出现。
    partial = target.with_name(target.name + f".partial-{uuid.uuid4().hex[:8]}")
    if partial.exists():
        shutil.rmtree(partial)
    partial.mkdir(parents=True)
    source_tree = layout.version_tree(version_id)
    try:
        actual_tree = _copy_verified_tree(manifest, source_tree, partial)
        # 标记文件在**校验之后**写：它不属于版本内容，不能参与 tree_digest。
        _write_marker(partial, version_id, manifest)
        if target.exists():
            shutil.rmtree(target)  # 能走到这里说明 target 是空目录或带标记的旧产物
        os.replace(partial, target)
    except BaseException:
        shutil.rmtree(partial, ignore_errors=True)
        raise

    return {
        "ok": True,
        "versionId": version_id,
        "target": str(target),
        "fileCount": manifest.fileCount,
        "contentHash": manifest.contentHash,
        "actualTreeHash": actual_tree,
        "marker": str(target / MARKER_NAME),
        "neverCopied": list(NEVER_COPIED),
    }


def _copy_verified_tree(manifest, source_tree: Path, partial: Path) -> str:
    for record in manifest.files:
        source = source_tree / Path(record.path)
        destination = partial / Path(record.path)
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, destination)
        actual = sha256_file(destination)
        if actual != record.sha256:
            raise FusionError(
                f"复制后哈希不符: {record.path} 期望 {record.sha256} 实际 {actual}"
            )
    actual_tree = tree_digest(
        (record.path, sha256_file(partial / Path(record.path))) for record in manifest.files
    )
    if actual_tree != manifest.contentHash:
        raise FusionError(
            f"整树哈希不符: 期望 {manifest.contentHash} 实际 {actual_tree}（存档可能已损坏）"
        )
    return actual_tree


def _write_marker(partial, version_id, manifest):
    marker = {
        "versionId": version_id,
        "contentHash": manifest.contentHash,
        "fileCount": manifest.fileCount,
        "materializedAt": _utc_now(),
        "note": "generated by vivian_agent.versioning.materialize; safe to re-materialize with force",
    }
    (partial / MARKER_NAME).write_text(
        json.dumps(marker, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
