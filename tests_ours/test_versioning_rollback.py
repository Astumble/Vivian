"""
行为测试：三条回滚/存档轨道的核心语义（单次精确 / 整体含 purge / 回滚可逆）。

所属层：测试（tests_ours）。
"""

from __future__ import annotations

from pathlib import Path

import pytest

from vivian_agent.shared.hashing import sha256_file
from vivian_agent.versioning import ledger, rollback, snapshots, store, verify, versions


def _seed(tmp_path: Path) -> store.StoreLayout:
    """建一个受管树 + 版本库，并归档基线、拍一张快照。"""
    layout = store.StoreLayout(root=tmp_path / "store", managed=tmp_path / "managed")
    layout.managed.mkdir(parents=True, exist_ok=True)
    (layout.managed / "a.py").write_text("A = 1\n", encoding="utf-8")
    (layout.managed / "b.py").write_text("B = 1\n", encoding="utf-8")
    store.ensure_layout(layout)
    versions.create_version(layout, "0001-baseline", source="baseline", pinned=True)
    store.write_current(layout, "0001-baseline")
    snapshots.take_snapshot(layout, label="seed")
    return layout


def test_precise_revert_restores_only_that_entry(tmp_path: Path) -> None:
    """单次回滚只还原该条目触碰的文件，兄弟文件哈希不变（验收 4）。"""
    layout = _seed(tmp_path)
    before = sha256_file(layout.managed / "a.py")
    sibling_before = sha256_file(layout.managed / "b.py")
    (layout.managed / "a.py").write_text("A = 999\n", encoding="utf-8")
    after = sha256_file(layout.managed / "a.py")
    entry = ledger.append_entry(
        layout.ledger_file,
        action="edit-file",
        actor="agent",
        target_version="0001-baseline",
        files=[{"path": "a.py", "before_sha256": before, "after_sha256": after}],
    )
    result = rollback.revert_entry(layout, entry.entry_id)
    assert result["ok"] is True
    assert sha256_file(layout.managed / "a.py") == before
    assert sha256_file(layout.managed / "b.py") == sibling_before


def test_precise_revert_refuses_when_blob_missing(tmp_path: Path) -> None:
    """before_sha256 没有 blob 时整次拒绝，不做部分回滚（反例）。"""
    layout = _seed(tmp_path)
    entry = ledger.append_entry(
        layout.ledger_file,
        action="edit-file",
        files=[{"path": "a.py", "before_sha256": "f" * 64, "after_sha256": "e" * 64}],
    )
    result = rollback.revert_entry(layout, entry.entry_id)
    assert result["ok"] is False and result["problems"]


def test_whole_restore_purges_files_outside_the_snapshot(tmp_path: Path) -> None:
    """整体回滚必须删除「快照里没有、树里存在」的受管文件（验收 5）。"""
    layout = _seed(tmp_path)
    stamp = snapshots.list_snapshots(layout)[0].stamp
    (layout.managed / "newcomer.py").write_text("extra\n", encoding="utf-8")
    (layout.managed / "a.py").write_text("DESTROYED\n", encoding="utf-8")
    result = rollback.restore_snapshot(layout, stamp)
    assert result.ok and "newcomer.py" in result.purged
    assert not (layout.managed / "newcomer.py").exists()
    assert verify.verify_tree_against_version(layout, "0001-baseline") == []


def test_whole_restore_without_purge_keeps_the_extra_file(tmp_path: Path) -> None:
    """purge_extras=False 时只覆盖不删除（这正是「不是回滚」的对照）。"""
    layout = _seed(tmp_path)
    stamp = snapshots.list_snapshots(layout)[0].stamp
    (layout.managed / "newcomer.py").write_text("extra\n", encoding="utf-8")
    result = rollback.restore_snapshot(layout, stamp, purge_extras=False)
    assert (layout.managed / "newcomer.py").exists()
    assert result.purged == ()


def test_rollback_is_itself_reversible(tmp_path: Path) -> None:
    """回滚前拍快照 ⇒ 能前滚回去（验收 6）。"""
    layout = _seed(tmp_path)
    stamp = snapshots.list_snapshots(layout)[0].stamp
    (layout.managed / "a.py").write_text("BROKEN\n", encoding="utf-8")
    broken = snapshots.take_snapshot(layout, label="broken")
    rollback.restore_snapshot(layout, stamp)
    forward = rollback.restore_snapshot(layout, broken.stamp)
    assert forward.ok
    assert (layout.managed / "a.py").read_text(encoding="utf-8") == "BROKEN\n"


def test_restore_missing_snapshot_raises(tmp_path: Path) -> None:
    """快照不存在必须报错（反例）。"""
    from vivian_agent.shared.errors import FusionError

    layout = _seed(tmp_path)
    with pytest.raises(FusionError):
        rollback.restore_snapshot(layout, "20200101-000000")
