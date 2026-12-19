"""只向本地替身发请求，核验真实分帧、网络中断和敏感配置隔离。"""
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from io import BytesIO
import json
import threading
from uuid import uuid4
import pytest

from vivian_agent.bootstrap import agents
from vivian_agent.infrastructure.chat_provider import ChatProvider, Profile, deltas
from vivian_agent.infrastructure.profiles import configure, profiles, remove
from vivian_agent.ports.secrets import MemorySecrets
from vivian_agent.workbench.api import WorkbenchService


@pytest.fixture
def configured(monkeypatch, tmp_path):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    profile = Profile("demo", "https://example.invalid/v1/chat/completions", "local-test")
    secrets = MemorySecrets()
    configure(profile, "private-fixture", secrets)
    return profile, secrets


def test_stream_provider_config(configured, tmp_path):
    profile, secrets = configured
    assert profiles() == [profile]
    assert "private-fixture" not in next(tmp_path.rglob("demo.json")).read_text("utf8")
    configure(profile, "rotated", secrets)
    changed = Profile("demo", "https://other.invalid/v1/chat/completions", "local-test")
    assert not secrets.get(changed.credential)
    with pytest.raises(ValueError):
        configure(changed, "test", secrets)
    with pytest.raises(ValueError):
        remove("../bad", secrets)
    remove("demo", secrets)
    assert profiles() == [] and not secrets.get(profile.credential)
    with pytest.raises(ValueError):
        ChatProvider(profile, secrets).chat("no credential")


@pytest.mark.parametrize("endpoint", ["http://localhost/chat/completions", "https://user:pass@sample/chat/completions",
                                      "https://example.invalid/path?key=test", "https://x/../chat/completions"])
def test_stream_provider_url(endpoint):
    with pytest.raises(ValueError):
        Profile("demo", endpoint, "qa")


@pytest.mark.parametrize("chunk", [b"", b"data: {}\n\n", b'data: {"error":"private"}\n\n', pytest.param(b"x" * 65537, id="oversized"),
                                   b'data: {"choices":[{"delta":{"tool_calls":[1]}}]}\n\n'])
def test_stream_provider_invalid(chunk):
    with pytest.raises(ValueError):
        list(deltas(BytesIO(chunk)))


def frame(part):
    return ("data: " + json.dumps({"choices": [{"delta": {"content": part}}]}, ensure_ascii=False)
            + "\r\n\r\n").encode()


def server_for(mode, posted, disconnected):
    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            data = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            posted.append((self.headers.get("Authorization") == "Bearer private-fixture", data))
            self.send_response(401 if mode == "error" else 200)
            self.send_header("Content-Type", "text/event-stream; charset=utf-8")
            self.end_headers()
            if mode == "error":
                return
            self.wfile.write(b": heartbeat\n\n" + frame("第一段"))
            if mode == "cancel":
                self.connection.settimeout(5)
                if self.rfile.read(1) == b"":
                    disconnected.set()
            elif mode == "ok":
                self.wfile.write(frame("乙") + b"data: [DONE]\n\n")

    return ThreadingHTTPServer(("127.0.0.1", 0), Handler)


@pytest.mark.parametrize("mode", ["ok", "cancel", "error", "truncated"])
def test_stream_provider_runtime(configured, tmp_path, monkeypatch, mode):
    profile, secrets = configured
    disconnected = threading.Event()
    posted = []
    with server_for(mode, posted, disconnected) as server:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        def factory(p):
            return ChatProvider(p, secrets, lambda *a, **kw: HTTPConnection("127.0.0.1", server.server_port, timeout=7))

        monkeypatch.setattr(agents, "make_provider", factory)
        wb = WorkbenchService(tmp_path / "workspace")
        note = wb.create_note({})["note"]["meta"]["id"]
        req = dict(agent="stream-demo", note_id=note, confirm=True, prompt="one", idempotency_key=str(uuid4()))
        try:
            key = wb.turns.start(req)["turn_id"]
            rt = wb.turns.active(key)
            events = []
            for e in rt.stream(key):
                events.append(e)
                if mode == "cancel" and e["type"] == "TextDelta":
                    rt.cancel(key)
            assert len(posted) == 1 and posted[0][0] and posted[0][1]["stream"]
            assert events[-1]["type"] == "TurnFinished"
            assert wb.turns.snapshot(key)["status"] == {"ok":"completed", "cancel":"cancelled"}.get(mode, "failed")
            assert "private-fixture" not in str(events) + str(wb.turns.store.lookup(key))
            if mode == "ok":
                assert [e["data"]["text"] for e in events if e["type"] == "TextDelta"] == ["第一段", "乙"]
                assert factory(profile).chat("test") == "第一段乙"
            if mode == "cancel":
                assert disconnected.wait(2)
        finally:
            wb.turns.shutdown()
            server.shutdown()
