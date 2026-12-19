"""关闭时仍保留上次可验证的版本。"""
from uuid import uuid4

from vivian_agent.bootstrap import workspace
from vivian_agent.infrastructure.migration import convert
from vivian_agent.infrastructure.recovery import HISTORY, restore
from vivian_agent.workbench.api import WorkbenchService


def test_sqlite_checkpoint_after_turn(tmp_path):
    old = WorkbenchService(tmp_path / "legacy")
    assert workspace.close_workbench(old) is None
    assert not (old.root / HISTORY).exists()
    wb = WorkbenchService(convert(old.workspace, tmp_path / "db"))
    note = wb.create_note({"title": "offline"})["note"]["meta"]["id"]
    row = wb.turns.start(dict(agent="fake", note_id=note, prompt="q", confirm=True, idempotency_key=str(uuid4())))
    key = row["turn_id"]
    rt = wb.turns.active(key)
    rt.cancel(key)
    list(rt.stream(key))
    wb.patch_note(note, {"task": "saved before closing"})
    archive = workspace.close_workbench(wb)
    assert archive.is_file()
    copy = WorkbenchService(restore(archive, tmp_path / "copy"))
    assert copy.notes.read(note)["tabs"]["task"] == "saved before closing"
    assert copy.turns.snapshot(key)["status"] == wb.turns.snapshot(key)["status"]
    copy.turns.shutdown()


def test_sqlite_checkpoint_failure_keeps_previous(tmp_path, monkeypatch, caplog):
    old = WorkbenchService(tmp_path / "legacy")
    old.turns.shutdown()
    wb = WorkbenchService(convert(old.workspace, tmp_path / "db"))
    prior = next((wb.root / HISTORY).glob("startup-*.zip"))
    raw = prior.read_bytes()

    def failure(repo):
        raise OSError("fixture-sensitive-path")

    monkeypatch.setattr(workspace, "checkpoint", failure)
    assert workspace.close_workbench(wb) is None
    assert "workspace_checkpoint_failed" in caplog.text
    assert "fixture-sensitive-path" not in caplog.text
    assert prior.read_bytes() == raw
