"""故障注入仅使用临时项目和离线数据。"""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import subprocess
import sys

import pytest
from vivian_agent.infrastructure.migration import convert
from vivian_agent.infrastructure.recovery import HISTORY, restore
from vivian_agent.workbench.api import WorkbenchService


@pytest.fixture
def sample(tmp_path):
    original = tmp_path / "original"
    old = WorkbenchService(original)
    a, b = [old.create_note({"title": name})["note"]["meta"]["id"] for name in ("甲", "乙")]
    old.create_edge({"from": a, "to": b})
    old.turns.shutdown()
    wb = WorkbenchService(convert(original, tmp_path / "db"))
    yield wb, a, b
    wb.turns.shutdown()


def state(wb):
    rows = wb.records.repository.snapshot()
    texts = {p.relative_to(wb.root): p.read_bytes() for p in wb.root.glob("nodes/*/*.md")}
    return rows, texts, wb.zones.ledger_file.read_bytes()


def test_sqlite_atomic_denial_and_body_rollback(sample):
    wb, a, _ = sample
    before = state(wb)
    assert not wb.create_note({"title": "rejected", "zone_id": "zone-missing"})["ok"]
    assert not wb.patch_note(a, {"task": "no", "append_log": "no", "zone_id": "zone-missing"})["ok"]
    assert state(wb) == before
    assert len(wb.notes.ids()) == 2
    assert not (wb.root / HISTORY / "pending").exists()


def test_sqlite_atomic_delete_error(sample, monkeypatch):
    wb, a, _ = sample
    before = state(wb)
    detach = wb.zones.detach_note

    def fail(note_id):
        detach(note_id)
        raise OSError("simulated storage failure")

    monkeypatch.setattr(wb.zones, "detach_note", fail)
    with pytest.raises(OSError):
        wb.delete_note(a)
    assert state(wb) == before
    monkeypatch.undo()
    assert wb.delete_note(a)["removed_edges"] == 1
    assert not (wb.root / "nodes" / a).exists()
    assert not (wb.root / HISTORY / "pending").exists()


def test_sqlite_atomic_concurrent_edits(sample):
    wb, a, _ = sample
    original = wb.notes.read(a)["tabs"]["task"]

    def write(text):
        return wb.patch_note(a, {"task": text, "base_text": original})

    with ThreadPoolExecutor(2) as workers:
        results = list(workers.map(write, ("first", "second")))
    assert sum(row["ok"] for row in results) == 1
    assert sum(bool(row.get("conflict")) for row in results) == 1
    assert wb.notes.read(a)["tabs"]["task"] in ("first", "second")


def test_sqlite_atomic_crash_blocks_and_recovers(sample, tmp_path):
    wb, a, _ = sample
    before = state(wb)
    code = """
import sys, os
from pathlib import Path
from vivian_agent.workbench.api import WorkbenchService
wb = WorkbenchService(Path(sys.argv[1]))
wb.notes._touch = lambda *_: os._exit(47)
wb.patch_note(sys.argv[2], {"task": "incomplete"})
"""
    root = Path(__file__).resolve().parents[1]
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    result = subprocess.run([sys.executable, "-B", "-c", code, str(wb.workspace), a],
                            cwd=root, timeout=20, creationflags=flags)
    assert result.returncode == 47
    with pytest.raises(ValueError):
        WorkbenchService(wb.workspace)
    archive = next((wb.root / HISTORY).glob("startup-*.zip"))
    recovered = WorkbenchService(restore(archive, tmp_path / "restored"))
    assert state(recovered) == before
    recovered.turns.shutdown()
