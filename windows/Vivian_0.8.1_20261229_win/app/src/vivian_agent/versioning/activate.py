"""
启用（activate）：门禁 → 真实替换（SwapCoordinator）→ 只有替换成功才写 current。

所属层：领域层（versioning）。
上游调用者：cli、selfcheck、M4。
下游依赖：store / snapshots / verify / ledger / approval；**运行时**才 import raven.core.runtime。

为什么这样设计（契约 §7）：
  `versions/current` 是**结果**，不是开关。必须先让替换机制真的把新一代装上去，
  再把指针挪过去；否则就是「改指针冒充热替换」，本轮任务书明文禁止。

关于 SwapCoordinator（读源码后的结论，见 docs/m3-verification.md §7）：
  它换的是**活着的** `RavenRuntime`（含 AgentLoop），`SwapCandidate` 里没有路径/版本字段，
  所以「磁盘版本 → 候选代」没有官方表示。本层因此把它包成 `GenerationSwapper` 协议：
  真实适配器要求调用方注入活会话与候选代；没有注入时**返回失败**（fail-closed），
  绝不在失败时去写 current。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Protocol, runtime_checkable

from vivian_agent.shared.errors import SwapFailed, VersionInvalid, VersionNotFound
from vivian_agent.versioning import snapshots, store, verify
from vivian_agent.versioning.approval import ApprovalGate, ApprovalRequest
from vivian_agent.versioning.contract import Manifest
from vivian_agent.versioning.ledger import append_entry


def _utc_now() -> str:
    """当前 UTC 时间串（给顺序证据用，精确到毫秒）。"""
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


@dataclass(frozen=True)
class SwapOutcome:
    """一次「整代替换」的结果。ok=False 时 current 绝对不能被改写。"""

    ok: bool
    mechanism: str
    detail: dict[str, Any] = field(default_factory=dict)
    generation: int | None = None


@runtime_checkable
class GenerationSwapper(Protocol):
    """
    整代替换协议的**唯一**接口（M3 里唯一允许的「启用」机制）。

    实现方必须在失败时返回 SwapOutcome(ok=False, ...) 或抛异常，并且（若机制本身承诺）
    保证旧代仍在服务。
    """

    def swap(self, manifest: Manifest) -> SwapOutcome:
        """把 manifest 对应的那一代装上去。"""
        ...


class SwapCoordinatorSwapper:
    """
    raven.core.runtime.SwapCoordinator 的适配器（真实机制，不是指针切换）。

    调用序列（与生产代码 gateway_commands.py 一致）：
        coordinator.begin() → stage(candidate) → take() → release()
    失败时 abort() 还槽，并返回 ok=False。

    ⚠️ 已知限制（未确认事项 U2，见报告 §7）：
        SwapCandidate 只接受**活着的** RavenRuntime（config/ec_config/provider/router/runtime），
        没有「版本目录」参数。所以本适配器要求调用方注入 coordinator 与 candidate_factory；
        没有注入时直接返回失败 —— 不假装成功。
    """

    def __init__(self, *, coordinator: Any | None = None, candidate_factory: Any | None = None) -> None:
        """
        参数：
            coordinator: 活的 SwapCoordinator 实例（None ⇒ swap 必然失败）。
            candidate_factory: 无参可调用，返回一个 SwapCandidate（None ⇒ swap 必然失败）。
        """
        self._coordinator = coordinator
        self._candidate_factory = candidate_factory

    def swap(self, manifest: Manifest) -> SwapOutcome:
        """
        用 SwapCoordinator 完成一次整代替换。

        参数：
            manifest: 要启用的版本清单。

        返回：
            SwapOutcome。失败时 ok=False 且 detail 说明原因。
        """
        if self._coordinator is None or self._candidate_factory is None:
            return SwapOutcome(
                ok=False,
                mechanism="SwapCoordinator",
                detail={
                    "reason": "没有活会话/候选代：SwapCoordinator 只能替换活着的 RavenRuntime（见 m3-verification §7）",
                    "version": manifest.id,
                },
            )
        coordinator = self._coordinator
        claimed = coordinator.begin()
        if claimed is not None:
            return SwapOutcome(
                ok=False,
                mechanism="SwapCoordinator",
                detail={"reason": f"begin() 拒绝: {claimed}", "version": manifest.id},
            )
        try:
            candidate = self._candidate_factory()
            coordinator.stage(candidate)
            taken = coordinator.take()
            if taken is None:
                raise SwapFailed("take() 返回 None：候选代没有交接成功")
            coordinator.release()
        except Exception as error:  # 替换链路上任何异常都必须还槽，且不许写 current
            coordinator.abort()
            return SwapOutcome(
                ok=False,
                mechanism="SwapCoordinator",
                detail={"reason": f"替换失败: {type(error).__name__}: {error}", "version": manifest.id},
            )
        return SwapOutcome(
            ok=True,
            mechanism="SwapCoordinator",
            detail={"version": manifest.id, "sequence": "begin→stage→take→release"},
            generation=getattr(coordinator, "generation", None),
        )


def activate_version(
    layout: store.StoreLayout,
    version_id: str,
    *,
    gate: ApprovalGate,
    swapper: GenerationSwapper,
    take_pre_snapshot: bool = True,
    actor: str = "user",
) -> dict[str, Any]:
    """
    按契约 §7 的顺序启用一个版本，并返回完整证据。

    参数：
        layout: 版本库 + 受管树路径。
        version_id: 要启用的版本。
        gate: 人工确认门禁（不通过抛 ApprovalDenied）。
        swapper: 整代替换机制（M3 唯一合法实现是 SwapCoordinator 适配器）。
        take_pre_snapshot: 启用前是否拍快照（契约要求「先存旧版」）。
        actor: 谁启用的。

    返回：
        含各步骤时间戳与替换结果的字典（顺序证据就靠这些时间戳）。

    异常：
        VersionNotFound / VersionInvalid / RollbackPathUnavailable / ApprovalDenied / SwapFailed。
    """
    manifest, checks, rollback_verified_at = _verify_activation(layout, version_id)
    snapshot_stamp, approved_at = _request_approval(layout, version_id, manifest, gate, actor, take_pre_snapshot)
    outcome, swapped_at = _swap_and_record(layout, version_id, manifest, swapper, actor)
    store.write_current(layout, version_id)
    append_entry(
        layout.ledger_file,
        action="activate-version",
        actor=actor,
        target_version=version_id,
        files=[],
        evidence={
            "contentHash": manifest.contentHash,
            "mechanism": outcome.mechanism,
            "snapshot": snapshot_stamp,
            "rollbackChecks": len(checks),
        },
    )
    return {
        "ok": True,
        "version": version_id,
        "contentHash": manifest.contentHash,
        "snapshot": snapshot_stamp,
        "mechanism": outcome.mechanism,
        "rollbackVerifiedAt": rollback_verified_at,
        "approvedAt": approved_at,
        "swappedAt": swapped_at,
        "activatedAt": _utc_now(),
    }


def _verify_activation(layout, version_id):
    manifest = store.read_manifest(layout, version_id)
    if manifest is None:
        raise VersionNotFound(f"版本不存在: {version_id}")
    problems = verify.verify_version(layout, version_id)
    if problems:
        raise VersionInvalid(f"存档自校验失败，拒绝启用: {problems}")
    checks = verify.assert_rollback_path(layout)  # 回滚路径必须先可用（PROMPT-SPEC §3.3）
    rollback_verified_at = _utc_now()
    return manifest, checks, rollback_verified_at


def _request_approval(layout, version_id, manifest, gate, actor, take_pre_snapshot):
    snapshot_stamp = None
    if take_pre_snapshot:
        snapshot_stamp = snapshots.take_snapshot(
            layout, label=f"pre-activate-{version_id}", actor=actor
        ).stamp
    gate.require(
        ApprovalRequest(
            version_id=version_id,
            content_hash=manifest.contentHash,
            file_count=manifest.fileCount,
            source=manifest.source,
            parent=manifest.parent,
            reason=f"启用版本 {version_id}",
        )
    )
    approved_at = _utc_now()
    return snapshot_stamp, approved_at


def _swap_and_record(layout, version_id, manifest, swapper, actor):
    outcome = swapper.swap(manifest)
    swapped_at = _utc_now()
    append_entry(
        layout.ledger_file,
        action="swap-generation",
        actor=actor,
        target_version=version_id,
        files=[],
        evidence={
            "ok": outcome.ok,
            "mechanism": outcome.mechanism,
            "detail": outcome.detail,
            "generation": outcome.generation,
        },
        reversible=False,
    )
    if not outcome.ok:
        raise SwapFailed(f"替换失败，current 未改动: {outcome.detail}")
    return outcome, swapped_at
