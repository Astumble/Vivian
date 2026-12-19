"""
测试：staged / active 隔离、审批门禁、审批记录、回滚（M5 阶段 4）。

所属层：测试（tests_ours）。
"""

from __future__ import annotations

from pathlib import Path

import pytest

from vivian_agent.skills.compose import compose_skill
from vivian_agent.skills.staged import ApprovalDenied, SkillStore, StageRejected


def _doc(name: str, *, derived: str = "cand-1"):
    """构造合法 skill。"""
    return compose_skill(
        name=name,
        goal=f"{name} 的目标",
        when_to_use=f"当需要 {name} 时使用。",
        steps=["第一步", "第二步"],
        verify="检查输出并记录哈希。",
        origin="agent-authored",
        derived_from=derived,
    )


def test_stage_does_not_activate(tmp_path: Path) -> None:
    """staged 不生效：active 区为空，只有 staged 里有文件（验收 7）。"""
    store = SkillStore(tmp_path)
    result = store.stage(_doc("alpha"))
    assert result["ok"] is True
    assert [item["name"] for item in store.list_staged()] == ["alpha"]
    assert store.list_active() == []
    assert not (tmp_path / "active" / "alpha").exists()


def test_stage_rejects_dangerous_skill(tmp_path: Path) -> None:
    """危险内容在 stage 阶段就被拒绝（不会落 staged）。"""
    store = SkillStore(tmp_path)
    doc = _doc("danger")
    doc.body["验证"] = "执行 rm -rf /tmp/data 清理"
    with pytest.raises(StageRejected):
        store.stage(doc)
    assert store.list_staged() == []


def test_rejection_keeps_skill_in_staged(tmp_path: Path) -> None:
    """拒绝（或超时未批）⇒ 原样留在 staged，active 不变。"""
    store = SkillStore(tmp_path)
    store.stage(_doc("beta"))
    with pytest.raises(ApprovalDenied):
        store.approve("beta", decider=lambda preview: False, actor="user")
    assert [item["name"] for item in store.list_staged()] == ["beta"]
    assert store.list_active() == []
    assert (tmp_path / "approvals" / "beta.json").exists() is False


def test_approval_moves_to_active_and_records(tmp_path: Path) -> None:
    """批准 ⇒ 进 active + 写 approvals 记录（谁批的 / 批的 hash / 时间）。"""
    store = SkillStore(tmp_path)
    staged = store.stage(_doc("gamma"))
    seen = {}

    def decider(preview: dict) -> bool:
        seen.update(preview)
        return True

    record = store.approve("gamma", decider=decider, actor="owner")
    assert store.list_staged() == []
    assert [item["name"] for item in store.list_active()] == ["gamma"]
    assert record["sha256"] == staged["sha256"] == seen["sha256"]
    assert "## 步骤" in seen["skill_md"]
    approval = (tmp_path / "approvals" / "gamma.json").read_text(encoding="utf-8")
    assert "owner" in approval and staged["sha256"] in approval


def test_active_hash_changes_with_content(tmp_path: Path) -> None:
    """active 集合的哈希随内容变化（版本化依据）。"""
    store = SkillStore(tmp_path)
    empty = store.active_hash()
    store.stage(_doc("delta"))
    store.approve("delta", decider=lambda preview: True)
    assert store.active_hash() != empty


def test_rollback_restores_previous_active_set(tmp_path: Path) -> None:
    """回滚：撤掉新 skill 后旧集合恢复（验收 10 的本地部分）。"""
    store = SkillStore(tmp_path)
    store.stage(_doc("one"))
    store.approve("one", decider=lambda preview: True)
    snapshot = store.snapshot_active()
    store.stage(_doc("two"))
    store.approve("two", decider=lambda preview: True)
    assert sorted(item["name"] for item in store.list_active()) == ["one", "two"]
    store.restore_active(snapshot)
    assert [item["name"] for item in store.list_active()] == ["one"]
