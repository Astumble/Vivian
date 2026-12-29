import json
import sqlite3
from pathlib import Path

import pytest
from vivian_agent.application.memory import Memory
from vivian_agent.application.memory_v7.release import ReleaseLab


@pytest.fixture
def lab(tmp_path):
    instance = ReleaseLab.create(tmp_path / "demo.sqlite", "demo")
    instance.memory.record("a", "青铜风铃", "青铜风铃")
    return instance


def stage(lab, mode="plugin", **options):
    return lab.stage(mode, query="青铜风铃", expected="a", **options)


def approve(lab, report):
    return lab.simulate_approval(report, confirm=True)


def test_isolation_and_report(lab, tmp_path):
    p = tmp_path / "other.sqlite"
    Memory(p, "demo")
    with pytest.raises(FileExistsError):
        ReleaseLab.create(p, "demo")
    with pytest.raises(PermissionError):
        ReleaseLab.open(p, "demo")
    with pytest.raises(PermissionError):
        ReleaseLab.open(lab.memory.path, "neighbor")
    report = stage(lab)
    assert report["evaluation"]["metrics"]["hit"] == 1
    assert lab.search("青铜风铃")["mode"] == "sparse"
    with pytest.raises(PermissionError):
        lab.simulate_approval(report)
    with pytest.raises(PermissionError):
        lab.activate(report)
    with pytest.raises(PermissionError):
        approve(lab, dict(report, revision=8))
    with pytest.raises(PermissionError):
        approve(lab, lab.stage("plugin", query="青铜风铃", expected="missing"))
    historic = Path(__file__).resolve().parents[2] / "reports/v7/V26/holdout.json"
    with pytest.raises(PermissionError):
        approve(lab, json.loads(historic.read_bytes()))
    assert lab.status()["revision"] == 0


@pytest.mark.parametrize("mode", ["plugin", "bundle", "engine"])
def test_cold_switch_rollback_and_replay(lab, mode):
    report = stage(lab, mode)
    ticket = approve(lab, report)
    with pytest.raises(PermissionError):
        lab.activate(report, "forged")
    lab.activate(report, ticket)
    cold = ReleaseLab.open(lab.memory.path, "demo")
    assert cold.status()["mode"] == mode
    found = cold.search("青铜风铃 青铜风铃")
    assert found["mode"] == mode and found["hits"][0]["id"] == "a"
    if mode in ("plugin", "bundle"):
        assert "dense" in found["hits"][0]["routes"]
    assert Memory(lab.memory.path, "demo").engine == "sparse"
    cold.memory.record("b", "山谷雪松", "保留")
    with pytest.raises(PermissionError):
        cold.rollback(expected_revision=1)
    with pytest.raises(PermissionError):
        cold.rollback(expected_revision=0, confirm=True)
    cold.rollback(expected_revision=1, confirm=True)
    assert lab.search("山谷雪松")["hits"][0]["id"] == "b"
    assert lab.status()["mode"] == "sparse" and lab.status()["revision"] == 2
    with pytest.raises(PermissionError):
        lab.activate(report, ticket)


def test_dimensions_and_pinned_rollback(lab):
    first = stage(lab)
    lab.activate(first, approve(lab, first))
    with pytest.raises(ValueError, match="REBUILD_REQUIRED"):
        stage(lab, "bundle")
    second = stage(lab, "bundle", rebuild=True)
    assert second["index"]["dimension"] != first["index"]["dimension"]
    assert lab.search("青铜风铃 青铜风铃")["hits"][0]["snapshot_id"] == first["index"]["snapshot_id"]
    lab.activate(second, approve(lab, second))
    lab.rollback(expected_revision=2, confirm=True)
    assert lab.status()["index"] == first["index"]
    assert lab.search("青铜风铃 青铜风铃")["hits"][0]["snapshot_id"] == first["index"]["snapshot_id"]


def test_missing_or_incomplete_index(lab):
    report = stage(lab)
    lab.activate(report, approve(lab, report))
    next_report = stage(lab)
    ticket = approve(lab, next_report)
    with sqlite3.connect(lab.memory.path) as db:
        db.execute("DELETE FROM v12_members")
    with pytest.raises(PermissionError):
        lab.activate(next_report, ticket)
    found = lab.search("青铜风铃")
    assert found["mode"] == "sparse" and found["fallback"] == "INVALID_INDEX"
    assert found["hits"][0]["id"] == "a"


def test_interrupted_switch_and_new_writes(lab):
    first = stage(lab, "engine")
    lab.activate(first, approve(lab, first))
    candidate = stage(lab, "bundle")
    pending = lab.begin_switch(candidate, approve(lab, candidate))
    lab.memory.record("b", "山谷雪松", "保留")
    with pytest.raises(PermissionError):
        lab.finish_switch(pending)
    restarted = ReleaseLab.open(lab.memory.path, "demo")
    assert restarted.status()["pending"]
    assert restarted.recover() and not restarted.recover()
    assert restarted.status()["mode"] == "engine"
    assert restarted.search("山谷雪松")["hits"][0]["id"] == "b"
    with pytest.raises(PermissionError):
        lab.finish_switch(pending)


def test_revision_and_pending_conflict(lab):
    left, right = stage(lab), stage(lab)
    a, b = approve(lab, left), approve(lab, right)
    with pytest.raises(PermissionError):
        lab.activate(left, b)
    pending = lab.begin_switch(left, a)
    with pytest.raises(PermissionError):
        lab.begin_switch(right, b)
    lab.finish_switch(pending)
    lab.rollback(expected_revision=1, confirm=True)
    with pytest.raises(PermissionError):
        lab.activate(right, b)


@pytest.mark.parametrize("change", ["build", "expiry", "data", "index"])
def test_changed_after_approval(lab, monkeypatch, change):
    from vivian_agent.application.memory_v7 import release
    report = stage(lab)
    ticket = approve(lab, report)
    if change == "build":
        monkeypatch.setattr(release, "_build", lambda: "other")
    elif change == "expiry":
        monkeypatch.setattr(release, "time", lambda: report["expires"])
    elif change == "data":
        lab.memory.record("b", "山谷雪松", "保留")
    else:
        stage(lab, "bundle", rebuild=True)
    with pytest.raises(PermissionError):
        lab.activate(report, ticket)
    assert lab.status()["revision"] == 0


def test_stale_bundle_falls_back(lab):
    report = stage(lab, "bundle")
    lab.activate(report, approve(lab, report))
    lab.memory.record("b", "山谷雪松", "保留")
    result = lab.search("山谷雪松")
    assert result["mode"] == "sparse" and result["fallback"] == "STALE_PROFILE"
    assert result["hits"][0]["id"] == "b"


def test_process_crash_before_commit(lab):
    from qa.benchmarks.stage8 import interrupt
    report = stage(lab, "plugin")
    lab.activate(report, approve(lab, report))
    lab.memory.record("b", "山谷雪松", "保留")
    result = interrupt(lab)
    assert result["revision"] == 1 and result["mode"] == "plugin"
    assert result["recovered"] and result["new_write"] == "b"
    assert lab.search("青铜风铃 青铜风铃")["hits"][0]["snapshot_id"] == report["index"]["snapshot_id"]
