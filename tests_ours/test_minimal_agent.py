import json
from pathlib import Path
import os
import sys

import pytest

from vivian_agent.service import LocalService
from native_app.minimal_adapter import minimal_adapters


@pytest.fixture
def service(tmp_path, monkeypatch):
    project = Path(os.environ.get("FUSION_MINIMAL_HOME", "D:/Model/minimal_agent"))
    if not (project / "agent/agent.py").is_file():
        pytest.skip("Local minimal_agent checkout unavailable")
    monkeypatch.setenv("FUSION_MINIMAL_PYTHON", sys.executable)
    monkeypatch.setenv("OPENAI_API_KEY", "local-only-test-credential")
    monkeypatch.setenv("OPENAI_BASE_URL", "http://127.0.0.1:9/v1")
    monkeypatch.setenv("AGENT_DEMO_MODE", "0")
    return LocalService(tmp_path, adapters=minimal_adapters(tmp_path)).workbench


def test_demo_uses_real_file_tools_and_notes(service, tmp_path):
    folder = tmp_path / "agent_workspace"
    folder.mkdir()
    (folder / "课堂练习.txt").write_text("private content", encoding="utf-8")
    (folder / ".env").write_text("secret", encoding="utf-8")
    note = service.create_note({"title": "工具回合"})["note"]["meta"]["id"]
    result = service.run_note(note, {"prompt": "看看目录", "confirm": True, "runner": "minimal_demo"})
    assert result["ok"], result
    assert result["simulated"] and result["turn"]["tools"] == ["list_files"]
    assert "课堂练习.txt" in result["turn"]["text"]
    log = service.notes.read(note)["tabs"]["log"]
    assert "list_files" in log and ".env" not in log and "private content" not in log
    assert "local-only-test-credential" not in json.dumps(result)


def test_model_requires_confirmation(service, tmp_path):
    note = service.create_note({"title": "确认"})["note"]["meta"]["id"]
    for confirm in (False, "false"):
        assert service.run_note(note, {"confirm": confirm, "runner": "minimal"})["needs_confirm"]
    assert service.run_flow({"runner": "minimal", "start": note})["needs_confirm"]
    assert not (tmp_path / "agent_workspace").exists()


def test_restricted_zone_prevents_file_tools(service, tmp_path, monkeypatch):
    note = service.create_note({"title": "受限"})["note"]["meta"]["id"]
    original = service.zones.enforce

    def restricted(meta, action, **kw):
        if action == "write_path":
            assert kw["path"] == "agent_workspace"
            return {"allowed": False}
        return original(meta, action, **kw)

    monkeypatch.setattr(service.zones, "enforce", restricted)
    result = service.run_note(note, {"confirm": True, "runner": "minimal_demo"})
    assert not result["ok"] and "未授权" in result["error"]
    assert not (tmp_path / "agent_workspace").exists()


def test_demo_downstream_uses_same_adapter(service):
    a, b = [service.create_note({"title": t})["note"]["meta"]["id"] for t in ("一", "二")]
    assert service.create_edge({"from": a, "to": b, "mode": "auto"})["ok"]
    result = service.run_note(a, {"runner": "minimal_demo", "confirm": True, "follow_auto": True})
    assert result["ok"] and result["auto"]["ran"]
    run = result["auto"]["run"]
    assert run["simulated"] and run["hops"][0]["tools"] == ["list_files"]
    assert result["turn"]["text"] in service.notes.read(b)["tabs"]["context"]
