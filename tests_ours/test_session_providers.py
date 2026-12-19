"""Only synthetic keys and local transports."""
import json
import secrets
from unittest.mock import Mock
import pytest
from native_app import providers


def settings(key):
    return dict(id="deepseek", model="test-model", secret=key, action="save")


def test_session_scope():
    db = providers.SessionProviders()
    key = secrets.token_hex(22)
    view = db.request(settings(key))
    assert view["active"] == "deepseek" and key not in json.dumps(view)
    assert key not in json.dumps(db.request(dict(action="list")))
    assert db.worker_config()["secret"] == key
    assert not db.request(dict(settings(""), id="openai"))["ok"]
    assert not db.request(dict(settings(key), id="https://example.invalid"))["ok"]
    assert not db.request(settings(key + "\n"))["ok"]
    assert not db.request(dict(settings(key), model=key))["ok"]
    assert not db.request(dict(settings(key), model="a\n"))["ok"]
    assert providers.SessionProviders().worker_config() is None
    assert db.request(dict(settings(secrets.token_hex()), id="openai"))["ok"]
    assert db.request(settings(""))["active"] == "deepseek"
    db.request(dict(action="clear", id="deepseek"))
    assert db.worker_config() is None and not db.request(settings(""))["ok"]


@pytest.mark.parametrize("code", [200, 301, 401, 403, 404, 429, 500, None])
def test_probe_no_secret_or_redirect(monkeypatch, code):
    key = secrets.token_hex()
    service = Mock()
    monkeypatch.setattr(providers, "HTTPSConnection", service)
    conn = service.return_value
    reply = conn.getresponse.return_value
    reply.status = code
    if code is None:
        conn.getresponse.side_effect = TimeoutError(key)
    reply.read.return_value = json.dumps({"data": [{"id": "test-model"}, {"id": key}]}).encode()
    db = providers.SessionProviders()
    result = db.request(dict(settings(key), action="test"))
    assert key not in json.dumps(result)
    assert result["ok"] is (code == 200)
    if code == 200:
        assert result["available"] and result["models"] == ["test-model"]
    assert db.worker_config() is None
    service.assert_called_once_with("api.deepseek.com", timeout=10)
    conn.request.assert_called_once_with("GET", "/models", headers={"Authorization": "Bearer " + key})
    conn.close.assert_called_once()


def test_minimal_uses_explicit_session(monkeypatch):
    from native_app.minimal_worker import client_for
    from types import SimpleNamespace
    import sys
    import openai

    key = secrets.token_hex()
    fake = Mock()
    monkeypatch.setitem(sys.modules, "agent.llm_client", fake)
    db = providers.SessionProviders()
    db.request(settings(key))
    client_for(db.worker_config(), SimpleNamespace(REQUEST_TIMEOUT_SECONDS=15))
    options = fake.OpenAILLMClient.call_args.kwargs
    assert options["api_key"] == key
    assert options["base_url"] == "https://api.deepseek.com"
    assert options["model_name"] == "test-model"
    with openai.OpenAI(api_key=key, base_url=options["base_url"]) as sdk:
        assert sdk.chat.completions


def test_application_keeps_session_out_of_workspace(tmp_path):
    import sys
    from native_app.minimal_adapter import MinimalAdapter
    from vivian_agent.workbench.api import WorkbenchService
    from tests.test_runtime_bridges import prepare

    project = tmp_path / "provider"
    prepare(project)
    (tmp_path / "agent_workspace").mkdir()
    module = project / "agent/llm_client.py"
    with module.open("a", encoding="utf8") as client:
        client.write("def OpenAILLMClient(**kw):\n    assert kw['model_name'] == 'test-model'\n    return kw\n")
    with (project / "agent/config.py").open("a", encoding="utf8") as config:
        config.write("REQUEST_TIMEOUT_SECONDS = 2\ndef read_api_key(): raise AssertionError()\n")
    adapter = MinimalAdapter(project, sys.executable, tmp_path, demo=False)
    wb = WorkbenchService(tmp_path, adapters={"minimal": adapter})
    key = secrets.token_hex(24)
    adapter.providers.request(settings(key))
    note = wb.create_note({"title": "session"})["note"]["meta"]["id"]
    result = wb.run_note(note, {"runner": "minimal", "confirm": True, "prompt": "hello"})
    assert result["ok"] and key not in json.dumps(result)
    for path in tmp_path.rglob("*"):
        if path.is_file():
            assert key.encode() not in path.read_bytes()
