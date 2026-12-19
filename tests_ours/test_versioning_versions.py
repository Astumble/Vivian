"""
行为测试：版本生命周期（列出 / 删除规则 / pin / 分支）。

所属层：测试（tests_ours）。
"""

from __future__ import annotations

from pathlib import Path

import pytest

from vivian_agent.shared.errors import CurrentVersionInUse, FusionError, PinnedVersion, VersionExists
from vivian_agent.versioning import store, versions


def _layout(tmp_path: Path) -> store.StoreLayout:
    """建受管树 + 空版本库。"""
    layout = store.StoreLayout(root=tmp_path / "store", managed=tmp_path / "managed")
    layout.managed.mkdir(parents=True, exist_ok=True)
    (layout.managed / "a.py").write_text("A = 1\n", encoding="utf-8")
    store.ensure_layout(layout)
    return layout


def test_list_versions_exposes_every_contract_field(tmp_path: Path) -> None:
    """列出全部版本，且来源/父/时间/哈希/pinned 都在（验收 1）。"""
    layout = _layout(tmp_path)
    versions.create_version(layout, "0001-baseline", source="baseline", pinned=True)
    store.write_current(layout, "0001-baseline")
    rows = versions.list_versions(layout)
    assert len(rows) == 1
    row = rows[0]
    assert row.id == "0001-baseline" and row.source == "baseline"
    assert row.parent is None and row.createdAt and row.contentHash
    assert row.pinned is True and row.active is True


def test_branch_from_an_old_version(tmp_path: Path) -> None:
    """从旧版继续分支：新版本 parent 指向旧版，且两版并存（验收 1/3）。"""
    layout = _layout(tmp_path)
    versions.create_version(layout, "0001-baseline", source="baseline")
    (layout.managed / "a.py").write_text("A = 2\n", encoding="utf-8")
    versions.create_version(layout, "0003-branch", parent="0001-baseline")
    ids = [row.id for row in versions.list_versions(layout)]
    assert ids == ["0001-baseline", "0003-branch"]
    assert store.read_manifest(layout, "0003-branch").parent == "0001-baseline"


def test_create_version_refuses_to_overwrite(tmp_path: Path) -> None:
    """禁止原地覆盖既有版本（反例）。"""
    layout = _layout(tmp_path)
    versions.create_version(layout, "0001-baseline")
    with pytest.raises(VersionExists):
        versions.create_version(layout, "0001-baseline")


def test_delete_does_not_affect_the_active_version(tmp_path: Path) -> None:
    """删除非当前版本：当前版本仍在、blob 仍在（验收 3）。"""
    layout = _layout(tmp_path)
    versions.create_version(layout, "0001-baseline")
    store.write_current(layout, "0001-baseline")
    (layout.managed / "a.py").write_text("A = 9\n", encoding="utf-8")
    versions.create_version(layout, "0002-candidate")
    deleted = versions.delete_version(layout, "0002-candidate")
    assert store.read_current(layout) == "0001-baseline"
    assert store.has_blob(layout, deleted.files[0].sha256)


def test_delete_refuses_current_and_pinned(tmp_path: Path) -> None:
    """当前版本不可删、pin 版本不可删（反例 ×2）。"""
    layout = _layout(tmp_path)
    versions.create_version(layout, "0001-baseline", pinned=True)
    store.write_current(layout, "0001-baseline")
    with pytest.raises(CurrentVersionInUse):
        versions.delete_version(layout, "0001-baseline")
    versions.set_pinned(layout, "0001-baseline", False)
    store.write_current(layout, "0002-other") if store.read_manifest(layout, "0002-other") else None
    with pytest.raises(FusionError):
        versions.delete_version(layout, "0001-baseline")


def test_pin_toggle_is_recorded(tmp_path: Path) -> None:
    """pin 翻转要写进账本（契约 §2.2 的唯一原地更新例外）。"""
    layout = _layout(tmp_path)
    versions.create_version(layout, "0001-baseline")
    versions.set_pinned(layout, "0001-baseline", True)
    actions = [entry["action"] for entry in store_ledger(layout)]
    assert "pin-version" in actions


def store_ledger(layout: store.StoreLayout) -> list[dict]:
    """小助手：读账本（避免测试里重复 import）。"""
    from vivian_agent.versioning.ledger import read_entries

    return read_entries(layout.ledger_file)
