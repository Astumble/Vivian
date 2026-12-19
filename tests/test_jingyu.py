from types import SimpleNamespace

import pytest

from native_app import jingyu


@pytest.mark.parametrize("response,status", [
    (ConnectionRefusedError(), "offline"),
    (TimeoutError(), "unavailable"),
    (b"not a bridge", "unavailable"),
    (b'{"version":"1.5.0"}', "unavailable"),
    (b'{"bridge":"online","version":"1.5.0","rendererReady":false}', "ready"),
])
def test_probe_identifies_bridge(monkeypatch, response, status):
    closed = []

    def connect():
        if isinstance(response, Exception):
            raise response

    def connection(host, port, timeout):
        assert (host, port) == ("127.0.0.1", 61942)
        assert timeout > 2.1
        return SimpleNamespace(
            connect=connect, request=lambda method, path: None,
            getresponse=lambda: SimpleNamespace(status=200, read=lambda limit: response),
            close=lambda: closed.append(True),
        )

    monkeypatch.setattr(jingyu.http.client, "HTTPConnection", connection)
    assert jingyu.probe() == status and closed == [True]


def test_connect_only_starts_when_port_is_free(monkeypatch):
    called = []
    status = iter(["ready", "unavailable", "offline", "ready", "offline"])
    monkeypatch.setattr(jingyu, "probe", lambda: next(status))
    monkeypatch.setattr(jingyu, "launch", lambda: called.append(1) or len(called) == 1)
    assert jingyu.connect()["ok"]
    assert not jingyu.connect()["ok"] and not called
    assert jingyu.connect()["ok"] and len(called) == 1
    assert not jingyu.connect()["ok"] and len(called) == 2


def test_launch_no_session_or_shell(monkeypatch, tmp_path):
    monkeypatch.setenv("FUSION_JINGYU_HOME", str(tmp_path))
    monkeypatch.setenv("FUSION_DESKTOP_SESSION", "test")
    monkeypatch.setenv("OPENAI_API_KEY", "test")
    assert not jingyu.launch()
    (tmp_path / "launch.py").touch()

    def capture(args, **kw):
        assert args[-3:] == ["--no-browser", "--port", "61942"]
        assert kw["cwd"] == tmp_path and "shell" not in kw
        assert not {"FUSION_DESKTOP_SESSION", "OPENAI_API_KEY"}.intersection(kw["env"])
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr(jingyu.subprocess, "run", capture)
    assert jingyu.launch()


@pytest.mark.parametrize("origin,port,resource,expected", [
    (50111, 61942, "SubFrame", []),
    (61942, 61942, "Script", []),
    (50111, 61942, "MainFrame", ["block"]),
    (61942, 50111, "Xhr", ["block"]),
    (50111, 50111, "Xhr", ["session"]),
    (61942, 61943, "Script", ["block"]),
])
def test_session_isolation(monkeypatch, origin, port, resource, expected):
    from PySide6.QtCore import QUrl
    from native_app.session import DesktopRequests, QWebEngineUrlRequestInfo

    monkeypatch.setenv("M9_SERVICE_PORT", "50111")
    monkeypatch.setenv("FUSION_DESKTOP_SESSION", "test")
    seen = []
    request = SimpleNamespace(
        requestUrl=lambda: QUrl(f"http://127.0.0.1:{port}/"),
        initiator=lambda: QUrl(f"http://127.0.0.1:{origin}"),
        resourceType=lambda: getattr(QWebEngineUrlRequestInfo.ResourceType, "ResourceType" + resource),
        block=lambda flag: seen.append("block"),
        setHttpHeader=lambda name, value: seen.append("session"),
    )
    DesktopRequests.interceptRequest(None, request)
    assert seen == expected
