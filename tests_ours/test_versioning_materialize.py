"""
行为测试：materialize（把版本落成独立目录，供 M4 实验分支隔离试跑）。

所属层：测试（tests_ours）。
"""

from __future__ import annotations

from pathlib import Path

import pytest

from vivian_agent.shared.errors import FusionError, VersionNotFound
from vivian_agent.versioning import materialize, store, versions


def _layout(tmp_path: Path) -> store.StoreLayout:
    """建受管树 + 基线版本；受管树里故意放一个被排除的 .venv 与 .raven-home。"""
    layout = store.StoreLayout(root=tmp_path / "store", managed=tmp_path / "managed")
    layout.managed.mkdir(parents=True, exist_ok=True)
    (layout.managed / "a.py").write_text("A = 1\n", encoding="utf-8")
    (layout.managed / "pkg").mkdir()
    (layout.managed / "pkg" / "b.py").write_text("B = 2\n", encoding="utf-8")
    (layout.managed / ".venv").mkdir()
    (layout.managed / ".venv" / "junk.py").write_text("J = 0\n", encoding="utf-8")
    (layout.managed / ".raven-home").mkdir()
    (layout.managed / ".raven-home" / "config.json").write_text("{}", encoding="utf-8")
    store.ensure_layout(layout)
    versions.create_version(layout, "0001-baseline", source="baseline")
    return layout


def test_materialize_copies_the_tree_and_verifies_hashes(tmp_path: Path) -> None:
    """落盘后逐文件 + 整树哈希都必须与 manifest 一致（验收 7 正例）。"""
    layout = _layout(tmp_path)
    target = tmp_path / "experiments" / "exp-01"
    result = materialize.materialize_version(layout, "0001-baseline", target)
    assert result["ok"] is True
    assert result["fileCount"] == 2
    assert result["actualTreeHash"] == result["contentHash"]
    assert (target / "a.py").read_text(encoding="utf-8") == "A = 1\n"
    assert (target / "pkg" / "b.py").is_file()
    assert (target / materialize.MARKER_NAME).is_file()


def test_materialize_never_carries_runtime_state(tmp_path: Path) -> None:
    """实验目录里绝不能出现 .venv / .raven-home（它们根本不在 manifest 里）。"""
    layout = _layout(tmp_path)
    target = tmp_path / "exp"
    materialize.materialize_version(layout, "0001-baseline", target)
    names = {path.name for path in target.rglob("*")}
    assert ".venv" not in names
    assert ".raven-home" not in names


def test_materialize_refuses_non_empty_target_without_force(tmp_path: Path) -> None:
    """目标非空且未加 force ⇒ 拒绝（反例：防误删用户目录）。"""
    layout = _layout(tmp_path)
    target = tmp_path / "exp"
    target.mkdir()
    (target / "user-file.txt").write_text("mine\n", encoding="utf-8")
    with pytest.raises(materialize.MaterializeRefused):
        materialize.materialize_version(layout, "0001-baseline", target)


def test_materialize_force_never_wipes_a_foreign_directory(tmp_path: Path) -> None:
    """即使加 force，缺标记文件的陌生目录也必须拒绝（安全边界）。"""
    layout = _layout(tmp_path)
    target = tmp_path / "exp"
    target.mkdir()
    (target / "user-file.txt").write_text("mine\n", encoding="utf-8")
    with pytest.raises(materialize.MaterializeRefused):
        materialize.materialize_version(layout, "0001-baseline", target, force=True)
    assert (target / "user-file.txt").is_file()


def test_materialize_force_rewrites_its_own_output(tmp_path: Path) -> None:
    """对上一次 materialize 的产物加 force 可以重跑（幂等更新）。"""
    layout = _layout(tmp_path)
    target = tmp_path / "exp"
    materialize.materialize_version(layout, "0001-baseline", target)
    again = materialize.materialize_version(layout, "0001-baseline", target, force=True)
    assert again["ok"] is True and (target / materialize.MARKER_NAME).is_file()


def test_materialize_refuses_target_inside_the_managed_tree(tmp_path: Path) -> None:
    """目标在受管树内 ⇒ 拒绝（否则会把自己复制进被版本化的树）。"""
    layout = _layout(tmp_path)
    with pytest.raises(materialize.MaterializeRefused):
        materialize.materialize_version(layout, "0001-baseline", layout.managed / "inside")


def test_materialize_refuses_target_inside_the_store(tmp_path: Path) -> None:
    """目标在版本库内 ⇒ 拒绝。"""
    layout = _layout(tmp_path)
    with pytest.raises(materialize.MaterializeRefused):
        materialize.materialize_version(layout, "0001-baseline", layout.root / "inside")


def test_materialize_unknown_version_raises(tmp_path: Path) -> None:
    """版本不存在必须报错（反例）。"""
    layout = _layout(tmp_path)
    with pytest.raises(VersionNotFound):
        materialize.materialize_version(layout, "9999-nope", tmp_path / "exp")
