"""可信扩展通过单一注册入口出现在工作台，禁止配置目录导入代码。"""
import json
import os
from pathlib import Path
import subprocess
import sys
from uuid import uuid4
import pytest
from vivian_agent.bootstrap import agents
from vivian_agent.workbench.api import WorkbenchService


def test_agent_registration(tmp_path, monkeypatch):
    def run(job, request):
        job.emit("TextDelta", text="ok")

    spec = agents.AgentSpec("sample", "离线样例", run)
    monkeypatch.setattr(agents, "EXTENSIONS", (*agents.EXTENSIONS, spec))
    wb = WorkbenchService(tmp_path)
    assert "sample" in {r["id"] for r in wb.list_notes()["agents"]}
    note = wb.create_note({})["note"]["meta"]["id"]
    key = wb.turns.start(dict(agent="sample", confirm=True, note_id=note, prompt="go",
                              idempotency_key=str(uuid4())))["turn_id"]
    events = list(wb.turns.active(key).stream(key))
    assert events[-1]["data"]["reason"] == "completed"
    for name in ["sample", "not valid", "stub"]:
        with pytest.raises(ValueError):
            wb.turns.register(name, "test", run)
    wb.turns.shutdown()


def test_agent_registration_collision(tmp_path, monkeypatch):
    from vivian_agent.infrastructure.chat_provider import Profile

    spec = agents.AgentSpec("stream-qa", "registered", lambda job, req: None)
    monkeypatch.setattr(agents, "EXTENSIONS", (spec,))
    profile = Profile("qa", "https://sample.invalid/chat/completions", "demo")
    monkeypatch.setattr(agents, "profiles", lambda: [profile, Profile("demo", profile.endpoint, "example")])
    wb = WorkbenchService(tmp_path)
    catalog = {row["id"]: row for row in wb.list_notes()["agents"]}
    assert catalog["stream-qa"]["label"] == "registered"
    assert "transport" not in catalog["stream-qa"]
    assert catalog["stream-demo"]["transport"] == "chat-completions"
    wb.turns.shutdown()


def test_agent_registration_crash_recovery(tmp_path):
    wb = WorkbenchService(tmp_path)
    store = wb.turns.store
    assert store.recover_interrupted() == 0 and not store.path.exists()
    note = wb.create_note({})["note"]["meta"]["id"]
    request = dict(agent="fake", confirm=True, note_id=note, prompt="private", idempotency_key=str(uuid4()))
    wb.turns.shutdown()
    script = """
import os, sys, json
from pathlib import Path
from vivian_agent.workbench.api import WorkbenchService
turns = WorkbenchService(Path(sys.argv[1])).turns
key = turns.start(json.loads(sys.stdin.read()))["turn_id"]
for event in turns.active(key).stream(key):
    if event["type"] == "ApprovalRequested":
        os._exit(47)
"""
    env = dict(os.environ, PYTHONPATH=str(Path(__file__).resolve().parents[1] / "src"), LOCALAPPDATA=str(tmp_path))
    crash = subprocess.run([sys.executable, "-B", "-c", script, str(tmp_path)], env=env,
                           input=json.dumps(request), text=True, timeout=15)
    assert crash.returncode == 47
    service = WorkbenchService(tmp_path).turns
    key = service.store.latest_id(note)
    initial = service.store.lookup(key)
    assert initial["status"] == "waiting" and "private" not in str(initial)
    assert service.store.recover_interrupted() == 1
    assert service.store.recover_interrupted() == 0
    assert service.store.lookup(key) == dict(initial, status="interrupted", pending=None)
    assert service.start(request)["status"] == "interrupted"
    assert service.active(key) is None
    service.shutdown()


def test_agent_registration_recovery_corrupt(tmp_path, caplog):
    store = WorkbenchService(tmp_path).turns.store
    store.path.write_bytes(b"broken")
    assert store.recover_interrupted() == 0
    assert store.path.read_bytes() == b"broken"
    assert "Turn recovery unavailable" in caplog.text
