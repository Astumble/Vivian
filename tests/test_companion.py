from types import SimpleNamespace
import io
import json

from native_app import companion, companion_host


def test_owned_stage_has_a_bounded_protocol(monkeypatch):
    lines = [{"port": 61550}, {"ok": True}, {"ok": True, "pet": True}]
    received = []
    process = SimpleNamespace(
        stdout=io.BytesIO(b"".join(json.dumps(x).encode() + b"\n" for x in lines)),
        stdin=io.BytesIO(), poll=lambda: None, wait=lambda **kw: received.append("exit"))
    monkeypatch.setattr(companion_host, "start", lambda: (process, None))
    room = companion.Companion()
    try:
        assert not room.request({"action": "pet", "enabled": True})["ok"]
        assert room.request({})["ok"] and companion.STAGE_PORT == 61550
        assert not room.request({"action": "play", "plan": {}})["ok"]
        assert not room.request({"action": "pet", "enabled": "false"})["ok"]
        assert room.request({"action": "pet", "enabled": True})["pet"]
        assert room.commands.get_nowait() == ("pet", 61550, True)
    finally:
        room.close()
        room.close()
    assert received == ["exit"] and companion.STAGE_PORT is None
    assert not room.request({})["ok"]


def test_renderer_origin_cannot_get_session_after_shutdown(monkeypatch):
    from PySide6.QtCore import QUrl
    from native_app.session import DesktopRequests, QWebEngineUrlRequestInfo

    monkeypatch.setenv("M9_SERVICE_PORT", "50111")
    monkeypatch.setenv("FUSION_DESKTOP_SESSION", "testing")
    for stage in (50112, None):
        monkeypatch.setattr(companion, "STAGE_PORT", stage)
        seen = []
        req = SimpleNamespace(
            requestUrl=lambda: QUrl("http://127.0.0.1:50111/desktop/plugins"),
            initiator=lambda: QUrl("http://127.0.0.1:50112"),
            resourceType=lambda: QWebEngineUrlRequestInfo.ResourceType.ResourceTypeXhr,
            block=lambda value: seen.append("blocked"),
            setHttpHeader=lambda *_: seen.append("sent"),
        )
        DesktopRequests.interceptRequest(None, req)
        assert seen == ["blocked"]
