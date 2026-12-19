"""
行为测试：启用必须「门禁通过 + 替换成功」才写 current（fail-closed）。

所属层：测试（tests_ours）。
"""

from __future__ import annotations

from pathlib import Path

import pytest

from vivian_agent.shared.errors import ApprovalDenied, FusionError, SwapFailed
from vivian_agent.versioning import activate, snapshots, store, versions
from vivian_agent.versioning.approval import ApprovalRequest
from vivian_agent.versioning.contract import Manifest


class _Gate:
    """测试用门禁：通过或拒绝由构造参数决定。"""

    def __init__(self, allow: bool) -> None:
        self.allow = allow

    def require(self, request: ApprovalRequest) -> None:
        if not self.allow:
            raise ApprovalDenied("测试拒绝")


class _Swapper:
    """测试用替换桩：成功或失败由构造参数决定，并记录调用。"""

    def __init__(self, ok: bool) -> None:
        self.ok = ok
        self.calls: list[str] = []

    def swap(self, manifest: Manifest) -> activate.SwapOutcome:
        self.calls.append(manifest.id)
        return activate.SwapOutcome(ok=self.ok, mechanism="test-double", detail={"v": manifest.id})


def _layout(tmp_path: Path) -> store.StoreLayout:
    """建受管树、基线版本、current 与快照（满足回滚路径检查）。"""
    layout = store.StoreLayout(root=tmp_path / "store", managed=tmp_path / "managed")
    layout.managed.mkdir(parents=True, exist_ok=True)
    (layout.managed / "a.py").write_text("A = 1\n", encoding="utf-8")
    store.ensure_layout(layout)
    versions.create_version(layout, "0001-baseline", source="baseline")
    store.write_current(layout, "0001-baseline")
    snapshots.take_snapshot(layout, label="seed")
    (layout.managed / "a.py").write_text("A = 2\n", encoding="utf-8")
    versions.create_version(layout, "0002-candidate", parent="0001-baseline")
    return layout


def test_activation_commits_only_after_gate_and_swap(tmp_path: Path) -> None:
    """门禁通过 + 替换成功 ⇒ 写 current 并记账（验收 9 的正例）。"""
    layout = _layout(tmp_path)
    swapper = _Swapper(ok=True)
    result = activate.activate_version(layout, "0002-candidate", gate=_Gate(True), swapper=swapper)
    assert result["ok"] and store.read_current(layout) == "0002-candidate"
    assert swapper.calls == ["0002-candidate"]


def test_denied_gate_leaves_current_untouched(tmp_path: Path) -> None:
    """门禁拒绝 ⇒ 不写 current、不调替换（fail-closed，反例）。"""
    layout = _layout(tmp_path)
    swapper = _Swapper(ok=True)
    with pytest.raises(ApprovalDenied):
        activate.activate_version(layout, "0002-candidate", gate=_Gate(False), swapper=swapper)
    assert store.read_current(layout) == "0001-baseline"
    assert swapper.calls == []


def test_failed_swap_leaves_current_untouched(tmp_path: Path) -> None:
    """替换失败 ⇒ 抛 SwapFailed，current 不变（**禁止改指针冒充热替换**）。"""
    layout = _layout(tmp_path)
    with pytest.raises(SwapFailed):
        activate.activate_version(layout, "0002-candidate", gate=_Gate(True), swapper=_Swapper(ok=False))
    assert store.read_current(layout) == "0001-baseline"


def test_real_swap_adapter_without_live_session_fails_closed() -> None:
    """真实 SwapCoordinator 适配器在没有活会话时必须报告失败，不得假装成功。"""
    from vivian_agent.versioning.contract import FileRecord

    manifest = Manifest(
        id="0002-x", source="agent-candidate", parent=None, createdAt="t",
        contentHash="0" * 64, fileCount=0, files=(), tests=None, pinned=False, note=None,
    )
    outcome = activate.SwapCoordinatorSwapper().swap(manifest)
    assert outcome.ok is False and outcome.mechanism == "SwapCoordinator"


def test_activation_requires_a_verified_rollback_path(tmp_path: Path) -> None:
    """回滚路径不可用（缺快照）时禁止启用：这是 PROMPT-SPEC §3.3 的硬顺序。"""
    layout = store.StoreLayout(root=tmp_path / "store2", managed=tmp_path / "managed2")
    layout.managed.mkdir(parents=True, exist_ok=True)
    (layout.managed / "a.py").write_text("A = 1\n", encoding="utf-8")
    store.ensure_layout(layout)
    versions.create_version(layout, "0001-baseline")
    store.write_current(layout, "0001-baseline")
    with pytest.raises(FusionError):
        activate.activate_version(layout, "0001-baseline", gate=_Gate(True), swapper=_Swapper(ok=True))
