"""独立工作区验证旧版导入、备份与恢复。"""
import pytest
from vivian_agent.infrastructure.migration import convert, inventory, WORKBENCH_DIR
from vivian_agent.infrastructure.storage import DB, SQLiteRepository
from vivian_agent.workbench.api import WorkbenchService


def test_migration_roundtrip(tmp_path):
    """真实旧接口创建两张模拟笔记与一条关系，验证原始字节。"""
    src = tmp_path / "old"
    service = WorkbenchService(src)
    a, b = [service.create_note({"title": t})["note"]["meta"]["id"] for t in ("中文", "B")]
    service.create_edge({"from": a, "to": b, "fromSide": "left", "toSide": "right"})
    service.patch_note(a, {"task": "一二三", "append_log": "demo"})
    before = inventory(src)
    for index in range(2):
        new = convert(src, tmp_path / f"copy{index}")
        db = SQLiteRepository(new / WORKBENCH_DIR)
        restore = tmp_path / f"restore{index}"
        restore.mkdir()
        db.backup(restore / DB)
        assert SQLiteRepository(restore).read("edges.json") == db.read("edges.json")
        out = convert(new, tmp_path / f"export{index}", export=True)
        assert before == inventory(src) == inventory(out)
        assert WorkbenchService(out).list_notes()["count"] == 2
        with pytest.raises(ValueError):
            convert(src, new)
        with pytest.raises(ValueError):
            db.import_rows({"valid.json": b"{}", "bad.json": b"{"})
        assert "valid.json" not in db.keys()


def test_migration_safety(tmp_path):
    """锁定、目录重叠、无效引用均拒绝。"""
    src = tmp_path / "old"
    WorkbenchService(src)
    with pytest.raises(ValueError):
        convert(src, src / "new")
    (src / WORKBENCH_DIR / "edges.json").write_text('[{"from":"missing","to":"other"}]')
    with pytest.raises(ValueError):
        convert(src, tmp_path / "new")
    (src / ".desktop.lock").touch()
    with pytest.raises(ValueError):
        convert(src, tmp_path / "busy")
