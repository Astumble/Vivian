"""
契约测试：数据结构序列化往返、contentHash 算法、current 文件字节形状。

所属层：测试（tests_ours）。先写契约测试，再写行为测试（CODE-STANDARD T5）。
"""

from __future__ import annotations

import hashlib
from pathlib import Path

import pytest

from vivian_agent.shared.errors import FusionError
from vivian_agent.shared.hashing import sha256_text, tree_digest
from vivian_agent.versioning import store
from vivian_agent.versioning.contract import FileRecord, Manifest


def test_file_record_round_trip() -> None:
    """FileRecord 序列化再反序列化必须完全相等（正例）。"""
    record = FileRecord(path="a/b.py", sha256="0" * 64, bytes=12, blob="0" * 64)
    assert FileRecord.from_dict(record.to_dict()) == record


def test_manifest_round_trip() -> None:
    """Manifest 往返必须保留每个契约字段（正例）。"""
    manifest = Manifest(
        id="0001-x",
        source="baseline",
        parent=None,
        createdAt="2026-10-17T00:00:00Z",
        contentHash="1" * 64,
        fileCount=1,
        files=(FileRecord(path="a.py", sha256="1" * 64, bytes=1, blob="1" * 64),),
        tests={"staticCheck": "pass"},
        pinned=False,
        note="n",
    )
    assert Manifest.from_dict(manifest.to_dict()) == manifest


def test_manifest_requires_the_id_field() -> None:
    """id 是唯一不可缺省的字段：缺它必须报错（反例）。"""
    with pytest.raises(KeyError):
        Manifest.from_dict({"source": "baseline"})


def test_manifest_reads_historical_rows_leniently() -> None:
    """读历史 manifest 时缺省字段按契约填默认值（正例，向后兼容 M2 数据）。"""
    manifest = Manifest.from_dict({"id": "0001-old"})
    assert manifest.id == "0001-old"
    assert manifest.source == "unknown" and manifest.pinned is False and manifest.files == ()


def test_tree_digest_matches_hand_computed_value() -> None:
    """contentHash 算法逐字节锁定：sha256(path \0 sha 排序后 join \n)。"""
    entries = [("b.py", "b" * 64), ("a.py", "a" * 64)]
    canonical = f"a.py\u0000{'a' * 64}\nb.py\u0000{'b' * 64}"
    assert tree_digest(entries) == sha256_text(canonical)
    # 顺序无关：输入反序必须得到同一个值
    assert tree_digest(reversed(entries)) == tree_digest(entries)


def test_empty_tree_digest_is_sha256_of_empty_string() -> None:
    """空树的 contentHash = sha256("")（合法值，不是错误）。"""
    assert tree_digest([]) == hashlib.sha256(b"").hexdigest()


def test_current_file_is_exactly_version_plus_newline(tmp_path: Path) -> None:
    """current 必须是「恰好 <id>\n」、无 BOM（契约 §3 硬性形状）。"""
    layout = store.StoreLayout(root=tmp_path / "store", managed=tmp_path / "managed")
    layout.managed.mkdir(parents=True, exist_ok=True)
    store.ensure_layout(layout)
    store.write_current(layout, "0001-baseline")
    raw = layout.current_file.read_bytes()
    assert raw == b"0001-baseline\n"
    assert not raw.startswith(b"\xef\xbb\xbf")


def test_write_current_rejects_multiline_id(tmp_path: Path) -> None:
    """带换行的版本 id 会破坏单行契约，必须拒绝（反例）。"""
    layout = store.StoreLayout(root=tmp_path / "s", managed=tmp_path / "m")
    layout.managed.mkdir(parents=True, exist_ok=True)
    with pytest.raises(ValueError):
        store.write_current(layout, "a\nb")


def test_scope_excludes_runtime_artifacts(tmp_path: Path) -> None:
    """__pycache__ / .pyc / 其他运行产物不得进入版本化范围。"""
    from vivian_agent.versioning.scope import list_tracked

    managed = tmp_path / "managed"
    (managed / "__pycache__").mkdir(parents=True)
    (managed / "__pycache__" / "x.pyc").write_bytes(b"junk")
    (managed / "keep.py").write_text("X = 1\n", encoding="utf-8")
    (managed / ".venv").mkdir()
    (managed / ".venv" / "y.py").write_text("Y = 1\n", encoding="utf-8")
    assert list_tracked(managed) == ["keep.py"]


def test_scope_missing_root_raises(tmp_path: Path) -> None:
    """受管树根不存在时必须报错（反例），不能返回空列表假装成功。"""
    from vivian_agent.versioning.scope import list_tracked

    with pytest.raises(FusionError):
        list_tracked(tmp_path / "nope")
