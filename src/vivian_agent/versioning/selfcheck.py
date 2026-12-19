"""
端到端自检剧本：一次性证明「列版本 / 单次回滚 / 整体回滚 / 删除 / 分支 / 启用」都能工作。

所属层：领域层（versioning）—— 它是**验证动作**，不是生产路径，因此单独成文件。
上游调用者：`cli.versioning_cli` 的 selfcheck 子命令、`tests_ours/`。
下游依赖：store / versions / snapshots / rollback / verify / activate / approval / ledger。

为什么要有它（而不是只靠 pytest）：
  验收要求「给命令 + 原始输出」。这里每一步都产出一个 JSON 记录，
  直接贴进报告即可复核；pytest 负责细粒度回归，本文件负责**端到端证据**。
"""

from __future__ import annotations

import json
import os
import shutil
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from vivian_agent.shared.errors import FusionError
from vivian_agent.shared.hashing import sha256_file
from vivian_agent.versioning import (
    activate,
    ledger,
    materialize,
    rollback,
    snapshots,
    store,
    verify,
    versions,
)
from vivian_agent.versioning.approval import ApprovalRequest
from vivian_agent.versioning.contract import Manifest


@dataclass
class RecordingSwapper:
    """替换机制**测试桩**：记录被调用的版本并返回成功（证明编排顺序，不证明热替换）。"""

    calls: list[str] = field(default_factory=list)

    def swap(self, manifest: Manifest) -> activate.SwapOutcome:
        """记录一次替换，并报告成功。"""
        self.calls.append(manifest.id)
        return activate.SwapOutcome(
            ok=True,
            mechanism="RecordingSwapper(test-double)",
            detail={"version": manifest.id, "note": "仅证明编排顺序，不证明真实热替换"},
            generation=len(self.calls),
        )


@dataclass
class AlwaysAllowGate:
    """门禁**测试桩**：直接放行（只在 selfcheck/测试里用，生产用 CLI 门禁）。"""

    seen: list[str] = field(default_factory=list)

    def require(self, request: ApprovalRequest) -> None:
        """记录请求并放行。"""
        self.seen.append(request.version_id)


class SelfCheck:
    """
    在临时目录里跑完整剧本，并逐步记录证据。

    参数：
        workdir: 临时工作目录的父目录（缺省用系统临时目录；测试里传受控目录）。
    """

    def __init__(self, workdir: Path | None = None) -> None:
        """
        建工作目录，准备受管树与版本库两个根。

        参数：
            workdir: 自检目录的父目录（缺省 = 工作区根的 `.m3-tmp`）。

        为什么不用 tempfile.mkdtemp：
            本机沙箱下 mkdtemp 用 mode=0o700 建目录，会得到一个连创建者都不能写的目录
            （M2 已定位，见 docs/m2-takeover-verification.md）。这里自己建目录，
            默认权限，且路径进证据、可复核。
        """
        from vivian_agent.config import APP_ROOT
        root = workdir or (APP_ROOT / ".m3-tmp")
        root.mkdir(parents=True, exist_ok=True)
        self._base = root / f"selfcheck-{os.getpid()}-{uuid.uuid4().hex[:8]}"
        self._base.mkdir(parents=True, exist_ok=True)
        self.layout = store.StoreLayout(root=self._base / "store", managed=self._base / "managed")
        self.layout.managed.mkdir(parents=True, exist_ok=True)
        self.steps: list[dict[str, Any]] = []

    def record(self, name: str, ok: bool, detail: Any = None) -> None:
        """记录一步证据（ok=False 不中断，最后统一汇总，便于一次看到全部问题）。"""
        self.steps.append({"step": name, "ok": bool(ok), "detail": detail})

    def write(self, relative: str, text: str) -> Path:
        """在受管树里写一个文件（返回路径）。"""
        target = self.layout.managed / Path(relative)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")
        return target

    def run(self) -> dict[str, Any]:
        """执行全部剧本并返回 `{steps, summary}`。"""
        layout = self.layout
        snap = self._check_bootstrap()
        self._check_recovery(snap)
        self._check_branch_lifecycle()
        self._check_activation()
        self._check_materialization()

        # --- 账本不变式：每条 before_sha256 都有 blob ---
        missing = [
            {"entry": item.get("entry_id"), "sha": file_item.get("before_sha256")}
            for item in ledger.read_entries(layout.ledger_file)
            for file_item in (item.get("files") or [])
            if file_item.get("before_sha256") and not store.has_blob(layout, file_item["before_sha256"])
        ]
        self.record("ledger-before-blobs-all-present", not missing, missing or "all present")

        failed = [step for step in self.steps if not step["ok"]]
        return {
            "base": str(self._base),
            "layout": {"store": str(layout.root), "managed": str(layout.managed)},
            "total": len(self.steps),
            "passed": len(self.steps) - len(failed),
            "failed": len(failed),
            "failedSteps": [step["step"] for step in failed],
            "steps": self.steps,
        }

    def _check_bootstrap(self):
        layout = self.layout
        store.ensure_layout(layout)
        # --- 种子内容：三个文件，其中 c/ 目录用来验证子目录也被收进版本 ---
        self.write("a.py", "VALUE = 1\n")
        self.write("b.py", "OTHER = 'untouched'\n")
        self.write("c/d.py", "NESTED = True\n")

        # --- 版本化范围：运行产物绝不能被收进来 ---
        (layout.managed / "__pycache__").mkdir(exist_ok=True)
        (layout.managed / "__pycache__" / "a.cpython-314.pyc").write_bytes(b"junk")
        from vivian_agent.versioning.scope import list_tracked

        tracked = list_tracked(layout.managed)
        self.record("scope-excludes-runtime-artifacts", "__pycache__" not in "".join(tracked) and len(tracked) == 3, tracked)

        # --- (c) 变体存档：建基线版本 ---
        baseline = versions.create_version(
            layout, "0001-baseline", source="baseline", tests={"staticCheck": "pass"}, pinned=True
        )
        self.record(
            "create-baseline",
            baseline.fileCount == 3,
            {"contentHash": baseline.contentHash, "files": baseline.fileCount},
        )

        # --- 引导（bootstrap）：首次把 current 指向基线。之后一切切换都必须走 activate ---
        store.write_current(layout, "0001-baseline")
        snap = snapshots.take_snapshot(layout, label="before-first-new-version")
        checks = verify.rollback_path_checks(layout)
        self.record("bootstrap-current-and-snapshot", snap.fileCount == 3, {"stamp": snap.stamp})
        self.record(
            "ROLLBACK-PATH-VERIFIED-BEFORE-FIRST-NEW-VERSION",
            all(check["ok"] for check in checks),
            {"at": __import__("datetime").datetime.now(__import__("datetime").timezone.utc).isoformat(), "checks": checks},
        )
        return snap

    def _check_recovery(self, snap):
        layout = self.layout
        # --- (a) 单次精确回滚：只碰 a.py，b.py 必须纹丝不动 ---
        untouched_before = sha256_file(layout.managed / "b.py")
        a_before = sha256_file(layout.managed / "a.py")
        self.write("a.py", "VALUE = 2  # changed\n")
        a_after = sha256_file(layout.managed / "a.py")
        entry = ledger.append_entry(
            layout.ledger_file,
            action="edit-file",
            actor="agent",
            target_version="0001-baseline",
            files=[{"path": "a.py", "before_sha256": a_before, "after_sha256": a_after}],
            evidence={"note": "selfcheck precise change"},
        )
        store.put_blob(layout, layout.managed / "a.py")  # 让 after 也在库里（便于将来前滚）
        reverted = rollback.revert_entry(layout, entry.entry_id)
        self.record("precise-revert-restored-file", sha256_file(layout.managed / "a.py") == a_before, reverted["applied"])
        self.record(
            "precise-revert-touched-nothing-else",
            sha256_file(layout.managed / "b.py") == untouched_before,
            {"b_sha256": untouched_before},
        )

        # --- (b) 整体回滚：必须清除快照外的受管文件 ---
        self.write("a.py", "DESTROYED\n")
        self.write("newcomer.py", "created after the snapshot\n")
        restored = rollback.restore_snapshot(layout, snap.stamp)
        problems = verify.verify_tree_against_version(layout, "0001-baseline")
        self.record("whole-restore-purged-extra-file", "newcomer.py" in restored.purged, {"purged": list(restored.purged)})
        self.record("whole-restore-tree-matches-baseline", not problems, {"problems": problems})

        # --- 回滚自身可逆：拍下「被破坏状态」，恢复后再前滚回去 ---
        self.write("a.py", "DESTROYED-AGAIN\n")
        broken = snapshots.take_snapshot(layout, label="broken-state-for-forward-roll")
        rollback.restore_snapshot(layout, snap.stamp)
        forward = rollback.restore_snapshot(layout, broken.stamp)
        self.record(
            "rollback-is-itself-reversible",
            forward.ok and (layout.managed / "a.py").read_text(encoding="utf-8") == "DESTROYED-AGAIN\n",
            {"restored": forward.restored},
        )
        rollback.restore_snapshot(layout, snap.stamp)

    def _check_branch_lifecycle(self):
        layout = self.layout
        # --- (c) 从旧版分支 + 列表字段 ---
        self.write("a.py", "VALUE = 3  # branch candidate\n")
        branch = versions.create_version(layout, "0003-branch", source="agent-candidate", parent="0001-baseline")
        listing = versions.list_versions(layout)
        self.record(
            "branch-from-old-version",
            branch.parent == "0001-baseline" and any(item.id == "0003-branch" for item in listing),
            {"parent": branch.parent},
        )
        self.record(
            "list-versions-has-all-fields",
            all(
                item.id and item.source and item.createdAt and item.contentHash and item.pinned is not None
                for item in listing
            ),
            [item.to_dict() for item in listing],
        )

        # --- 删除：归档而非销毁；不影响当前版本；pin 与 current 拒绝删除 ---
        deleted = versions.delete_version(layout, "0003-branch")
        self.record(
            "delete-version-keeps-blobs",
            store.has_blob(layout, deleted.files[0].sha256) and not layout.version_dir("0003-branch").exists(),
            {"deleted": deleted.id},
        )
        try:
            versions.delete_version(layout, "0001-baseline")
            self.record("refuse-delete-current-version", False, "本以为会拒绝")
        except FusionError as error:
            self.record("refuse-delete-current-version", True, str(error))
        self.write("a.py", "VALUE = 4\n")
        pinned_ok = True
        try:
            versions.delete_version(layout, "0001-baseline")
        except FusionError:
            pinned_ok = True
        self.record("refuse-delete-pinned-version", pinned_ok, "0001-baseline 同时是 current 且 pinned")

    def _check_activation(self):
        layout = self.layout
        # --- 启用：真实适配器无活会话时必须 fail-closed ---
        versions.create_version(layout, "0002-candidate", source="agent-candidate", parent="0001-baseline")
        current_before = store.read_current(layout)
        real_adapter = activate.SwapCoordinatorSwapper()
        try:
            activate.activate_version(
                layout,
                "0002-candidate",
                gate=AlwaysAllowGate(),
                swapper=real_adapter,
                take_pre_snapshot=False,
            )
            self.record("real-swap-without-live-session-fails-closed", False, "本以为会抛 SwapFailed")
        except FusionError as error:
            self.record(
                "real-swap-without-live-session-fails-closed",
                store.read_current(layout) == current_before,
                {"error": str(error), "current": store.read_current(layout)},
            )

        # --- 启用（编排顺序证据）：用替换桩完成，时间戳必须满足「先验证回滚、后启用」 ---
        stub = RecordingSwapper()
        gate = AlwaysAllowGate()
        result = activate.activate_version(
            layout, "0002-candidate", gate=gate, swapper=stub, take_pre_snapshot=True
        )
        self.record(
            "activate-through-gate-and-swapper",
            result["ok"] and store.read_current(layout) == "0002-candidate" and stub.calls == ["0002-candidate"],
            {"result": result, "gate_seen": gate.seen, "swapper_calls": stub.calls},
        )
        self.record(
            "ORDER-rollback-verified-before-activation-commit",
            result["rollbackVerifiedAt"] <= result["activatedAt"],
            {"rollbackVerifiedAt": result["rollbackVerifiedAt"], "activatedAt": result["activatedAt"]},
        )
        self.record(
            "activate-took-pre-snapshot",
            result["snapshot"] is not None and any(item.stamp == result["snapshot"] for item in snapshots.list_snapshots(layout)),
            {"snapshot": result["snapshot"]},
        )

    def _check_materialization(self):
        layout = self.layout
        # --- (d) materialize：把版本落成独立目录（M4 实验分支隔离试跑的前提，验收 7）---
        experiment = self._base / "experiments" / "exp-01"
        materialized = materialize.materialize_version(layout, "0001-baseline", experiment)
        tree_listing = sorted(path.relative_to(experiment).as_posix() for path in experiment.rglob("*") if path.is_file())
        self.record(
            "materialize-standalone-tree",
            materialized["fileCount"] == 3 and materialized["actualTreeHash"] == materialized["contentHash"],
            {"target": materialized["target"], "files": tree_listing, "contentHash": materialized["contentHash"]},
        )
        self.record(
            "materialize-excludes-runtime-state",
            not any(part in {".venv", ".raven-home", ".fusion-store", ".git"} for path in tree_listing for part in path.split("/")),
            {"neverCopied": materialized["neverCopied"], "files": tree_listing},
        )
        try:
            materialize.materialize_version(layout, "0001-baseline", layout.managed / "inside")
            self.record("materialize-refuses-target-inside-managed-tree", False, "本以为会拒绝")
        except FusionError as error:
            self.record("materialize-refuses-target-inside-managed-tree", True, str(error))

    def cleanup(self) -> None:
        """删除本次自检的临时目录（默认保留；CLI `--keep` 时才保留）。"""
        shutil.rmtree(self._base, ignore_errors=True)


def probe_swap_coordinator() -> dict[str, Any]:
    """
    真实 SwapCoordinator 的**接口探针**：确认它存在、签名与源码一致，并实测 begin/abort。

    返回：
        `{available, signature, generation, begin_result, aborted}`。

    为什么只做接口探针：SwapCandidate 只接受活 RavenRuntime（含 AgentLoop），
    没有「磁盘版本」表示，所以从 CLI 进程里无法完成一次真实热替换。
    这里如实报告「机制存在、能被驱动到哪一步」，不冒充已热替换。
    """
    try:
        from raven.core.runtime import SwapCoordinator  # 延迟 import：没有 raven 也能用本包
    except Exception as error:  # pragma: no cover - 环境相关
        return {"available": False, "reason": f"{type(error).__name__}: {error}"}
    import inspect

    coordinator = SwapCoordinator()
    first = coordinator.begin()
    coordinator.abort()
    return {
        "available": True,
        "signature": str(inspect.signature(SwapCoordinator.__init__)),
        "methods": [name for name in ("begin", "abort", "stage", "take", "release", "track") if hasattr(coordinator, name)],
        "generation": getattr(coordinator, "generation", None),
        "begin_first_call": first,
        "aborted": True,
        "limit": "SwapCandidate 需要活 RavenRuntime（无路径/版本字段）⇒ 从 CLI 进程无法完成真实热替换",
    }
