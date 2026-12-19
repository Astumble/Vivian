"""通过真实回环连接验证 SSE 和同步宿主桥。"""
from http.server import ThreadingHTTPServer
import json
import threading
import time
from urllib.request import build_opener, ProxyHandler, Request
from uuid import uuid4
from urllib.error import HTTPError
import pytest

from vivian_agent.service import LocalService
from vivian_agent.ui.shell import _Handler


def test_runtime_http(tmp_path):
    """断点续传不会重复启动，拒绝后正常结束。"""
    service = LocalService(tmp_path)
    wb = service.workbench
    note = wb.create_note({"title": "demo"})["note"]["meta"]["id"]
    handler = type("Offline", (_Handler,), {"service": service})
    client = build_opener(ProxyHandler({}))
    with ThreadingHTTPServer(("127.0.0.1", 0), handler) as server:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        url = f"http://127.0.0.1:{server.server_port}/api/v1/"

        def call(path, body=None):
            raw = json.dumps(body).encode() if body else None
            with client.open(Request(url+path, raw, {"Content-Type": "application/json"}), timeout=5) as f:
                return json.load(f)["data"]

        try:
            assert "fake" in {row["id"] for row in call("agents")["agents"]}
            for headers in ({"Host": "invalid"}, {"Origin": "https://invalid.example"}):
                with pytest.raises(HTTPError) as rejected:
                    client.open(Request(url+"agents", headers=headers), timeout=5)
                assert rejected.value.code == 403
            cursor = wb.turns.events.cursor
            req = dict(agent="fake", note_id=note, prompt="ok", confirm=True, idempotency_key=str(uuid4()))
            lookup = "turns?note_id=" + note
            assert call(lookup) == {"turn": None}
            for path in ("turns", "turns?note_id=a&note_id=b", "turns?note_id=missing"):
                with pytest.raises(HTTPError) as err:
                    call(path)
                assert err.value.code == (404 if path.endswith("missing") else 400)
            key = call("turns", req)["turn_id"]
            assert call("turns", req)["turn_id"] == key
            assert call(lookup + "&idempotency_key=" + req["idempotency_key"])["turn"]["turn_id"] == key
            assert call(lookup + "&idempotency_key=" + str(uuid4())) == {"turn": None}
            with client.open(url + "events?since=" + cursor, timeout=5) as f:
                assert f.readline().startswith(b"id: ")
                event = json.loads(f.readline()[6:])
                assert event["turn_id"] == key and event["seq"] == 1
            with client.open(Request(url+"events", headers={"Last-Event-ID": event["event_id"]}), timeout=5) as f:
                data = next(line for line in f if line.startswith(b"data: "))
                assert json.loads(data[6:])["seq"] == 2
            for _ in range(100):
                row = call("turns/" + key)
                if row["pending"]:
                    break
                time.sleep(.04)
            restored = call(lookup)["turn"]
            assert restored["turn_id"] == key and restored["pending"] == row["pending"]
            assert restored["cursor"] == row["cursor"]
            call("approvals/" + row["pending"]["tool_call_id"], dict(turn_id=key, decision="deny"))
            for _ in range(100):
                if call("turns/"+key)["status"] == "completed":
                    break
                time.sleep(.04)
            assert call("turns/"+key)["status"] == "completed"
            saved = call(lookup)["turn"]
            assert saved["status"] == "completed" and saved["pending"] is None
            assert [x["decision"] for x in saved["calls"] if x["type"] == "Approval"] == ["deny"]
        finally:
            server.shutdown()


def test_runtime_host_offline(tmp_path):
    """注入宿主回声函数，没有模型请求。"""
    wb = LocalService(tmp_path).workbench
    note = wb.create_note({"title": "demo"})["note"]["meta"]["id"]
    wb.flows.adapters["host"].caller = lambda *args: dict(ok=True, text="mock")
    req = dict(agent="raven-turn", note_id=note, prompt="ok", confirm=True, idempotency_key=str(uuid4()))
    key = wb.turns.start(req)["turn_id"]
    runtime = wb.turns.active(key)
    assert not runtime.health()["cancel"]
    assert [e["type"] for e in runtime.stream(key)] == ["TurnStarted", "TextDelta", "TurnFinished"]
    assert wb.turns.snapshot(key)["text"] == "mock"
