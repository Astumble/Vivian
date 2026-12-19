"""只在独立目录验证 SQLite 启动、恢复与兼容导出。"""
from zipfile import ZipFile

import pytest

from vivian_agent.config import WORKBENCH_DIR
from vivian_agent.infrastructure.migration import convert, inventory
from vivian_agent.infrastructure.recovery import HISTORY, restore
from vivian_agent.infrastructure.storage import DB, SQLiteRepository
from vivian_agent.workbench.api import WorkbenchService


@pytest.fixture
def migrated(tmp_path):
    original = tmp_path / "json"
    old = WorkbenchService(original)
    a, b = [old.create_note({"title": t})["note"]["meta"]["id"] for t in ("甲", "乙")]
    old.create_edge({"from": a, "to": b})
    old.patch_note(a, {"task": "正文\nα"})
    old.turns.shutdown()
    before = inventory(original)
    project = convert(original, tmp_path / "sqlite")
    yield project, a, b
    assert inventory(original) == before


def test_sqlite_workspace_reopen_export(migrated, tmp_path):
    project, a, b = migrated
    wb = WorkbenchService(project)
    assert isinstance(wb.records.repository, SQLiteRepository)
    assert wb.notes.read(a)["tabs"]["task"] == "正文\nα"
    assert wb.patch_note(a, {"task": "二次编辑"})["ok"]
    zone = wb.create_zone({"capability": "workspace"})["zone"]["id"]
    assert wb.assign_note(b, {"zone_id": zone})["ok"]
    assert wb.run_note(a, {"runner": "stub", "confirm": True})["ok"]
    wb.turns.shutdown()
    reopened = WorkbenchService(project)
    assert reopened.notes.read(a)["tabs"]["task"] == "二次编辑"
    assert len(reopened.flows.list_runs()) == 1
    assert not list(reopened.root.rglob("*.json"))
    reopened.turns.shutdown()
    out = convert(project, tmp_path / "export", export=True)
    assert not (out / WORKBENCH_DIR / HISTORY).exists()
    old = WorkbenchService(out)
    assert old.notes.read(b)["meta"]["zone_id"] == zone
    assert old.edges.list() == reopened.edges.list()
    assert old.notes.read(a)["tabs"] == reopened.notes.read(a)["tabs"]
    old.turns.shutdown()


def test_sqlite_workspace_backup_retention_restore(migrated, tmp_path):
    project, a, b = migrated
    root = project / WORKBENCH_DIR
    history = root / HISTORY
    for text in ("1", "2", "3", "4"):
        wb = WorkbenchService(project)
        wb.patch_note(a, {"task": text})
        wb.turns.shutdown()
    for _ in range(2):
        WorkbenchService(project).turns.shutdown()
    archives = sorted(history.glob("*.zip"), key=lambda p: p.stat().st_mtime_ns)
    assert len(archives) == 3
    target = tmp_path / "restored"
    with pytest.raises(ValueError):
        restore(archives[-1], project)
    (root / DB).write_bytes(b"broken db")
    with pytest.raises(ValueError):
        WorkbenchService(project)
    assert (root / DB).read_bytes() == b"broken db"
    restore(archives[-1], target)
    wb = WorkbenchService(target)
    assert wb.notes.read(a)["tabs"]["task"] == "4"
    assert len(wb.edges.list()) == 1
    wb.turns.shutdown()
    with ZipFile(archives[-1], "a") as z:
        z.writestr("../escape", b"bad")
    with pytest.raises(ValueError):
        restore(archives[-1], tmp_path / "refused")
    assert not (tmp_path / "refused").exists()


@pytest.mark.parametrize("fault", ["missing", "mixed", "body", "version"])
def test_sqlite_workspace_never_falls_back(migrated, fault):
    project, a, b = migrated
    root = project / WORKBENCH_DIR
    if fault == "missing":
        (root / DB).unlink()
    elif fault == "mixed":
        (root / "edges.json").write_bytes(b"[]")
    elif fault == "body":
        (root / "nodes" / a / "task.md").unlink()
    else:
        with SQLiteRepository(root).transaction() as db:
            db.execute("UPDATE workspace_meta SET version=100")
    with pytest.raises(ValueError):
        WorkbenchService(project)
    assert not (root / "zones/zone-default.json").exists()
    assert not (root / "nodes" / b / "meta.json").exists()
