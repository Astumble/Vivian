"""Failure reports must be useful through both streaming and restored turns."""
import json

import pytest

from test_workbench import run_turn
from vivian_agent.workbench.api import WorkbenchService


def test_no_key_fails_before_launch_with_stable_error(tmp_path, monkeypatch):
    monkeypatch.delenv("VIVIAN_API_KEY", raising=False)
    monkeypatch.setenv("VIVIAN_HOME", str(tmp_path / "data"))
    monkeypatch.setenv("VIVIAN_BASE_URL", "http://127.0.0.1:1")
    root = tmp_path / "work"
    state, events = run_turn(WorkbenchService(root), "hello")
    assert state["status"] == "failed"
    assert state["error_code"] == "DEEPSEEK_KEY_MISSING"
    assert events[-2]["data"] == {"code": state["error_code"]}
    assert WorkbenchService(root).turns.snapshot(state["turn_id"])["error_code"] == state["error_code"]
    assert not (tmp_path / "data/runtime").exists()


@pytest.mark.parametrize("bad", ["bad\x00paste", "sk-short", "sk-broken key-01234567890123"])
def test_legacy_paste_rejected_before_start_and_reloads_after_edit(tmp_path, monkeypatch, bad):
    from vivian_settings import _transform, save
    from vivian_agent.extensions.agents.review import use_deepseek, chat_key, endpoint
    keyfile = tmp_path / "fake.dpapi"
    keyfile.write_bytes(_transform(json.dumps({"chat": bad}).encode(), True))
    monkeypatch.delenv("VIVIAN_API_KEY", raising=False)
    monkeypatch.setenv("VIVIAN_HOME", str(tmp_path / "data"))
    monkeypatch.setenv("VIVIAN_MODEL", "test")
    monkeypatch.setenv("VIVIAN_BASE_URL", "http://127.0.0.1:1")
    try:
        use_deepseek(keyfile)
        assert endpoint() == "https://api.deepseek.com/anthropic"
        state, events = run_turn(WorkbenchService(tmp_path / "work"), "test")
        assert state["status"] == "failed" and state["error_code"] == "DEEPSEEK_KEY_FORMAT"
        assert events[-2]["data"] == {"code": state["error_code"]}
        assert bad not in json.dumps([state, events])
        assert not (tmp_path / "data/runtime").exists()
        good = "sk-" + "mock-secret-01-" * 3 + "end"
        save({"chat": good}, keyfile)
        assert chat_key() == good
        save({}, keyfile)
        assert not chat_key()
    finally:
        use_deepseek(None)


@pytest.mark.parametrize(("status", "code"), [(401, "DEEPSEEK_AUTH"), (402, "DEEPSEEK_BALANCE")])
def test_harness_rejections_report_status_without_revealing_remote_body(tmp_path, monkeypatch, status, code):
    import threading
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    from test_workbench import configure

    class Rejection(BaseHTTPRequestHandler):
        def do_POST(self):
            self.rfile.read(int(self.headers["content-length"]))
            payload = json.dumps({"type": "error", "error": {
                "type": "authentication_error" if status == 401 else "insufficient_balance",
                "message": "private-response-do-not-display"}}).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def log_message(self, *args):
            pass

    with ThreadingHTTPServer(("127.0.0.1", 0), Rejection) as provider:
        provider.url = f"http://127.0.0.1:{provider.server_port}"
        configure(monkeypatch, tmp_path, provider)
        worker = threading.Thread(target=provider.serve_forever, daemon=True)
        worker.start()
        try:
            state, events = run_turn(WorkbenchService(tmp_path / "work"), "test rejection")
        finally:
            provider.shutdown()
            worker.join()
    assert state["status"] == "failed" and state["error_code"] == code
    assert events[-2]["data"] == {"code": code}
    assert "private-response" not in json.dumps([state, events])
