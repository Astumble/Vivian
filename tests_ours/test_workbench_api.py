"""
HTTP 层测试：路由表 + 静态白名单 + M7 笔记/箭头/方框/数据流的请求形状。

所属层：测试（tests_ours）。
为什么要在测试里真起一个 HTTP 服务器：
  M7 的前端只通过 HTTP 说话；直接调 Python 方法测不到 Content-Type、状态码、
  DELETE/PATCH 路由和静态白名单这些"真正会坏"的地方。
"""

from __future__ import annotations

import json
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest

from vivian_agent.service import LocalService
from vivian_agent.ui import shell


class _Server:
    """把 shell._Handler 绑到一个临时端口上跑。"""

    def __init__(self, workspace: Path) -> None:
        service = LocalService(workspace, host_url="http://127.0.0.1:9")
        handler = type("BoundHandler", (shell._Handler,), {"service": service})
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        self.thread = threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)

    def __enter__(self) -> str:
        self.thread.start()
        return f"http://127.0.0.1:{self.server.server_address[1]}"

    def __exit__(self, *args) -> None:
        self.server.shutdown()


def _request(base: str, method: str, path: str, body: dict | None = None) -> tuple[int, dict, str]:
    """发一次请求，返回 (status, headers, text)。"""
    data = None if body is None else json.dumps(body).encode("utf-8")
    request = urllib.request.Request(base + path, data=data, method=method, headers={"content-type": "application/json"})
    with urllib.request.urlopen(request, timeout=15) as response:
        return response.status, dict(response.headers), response.read().decode("utf-8")


def _json(text: str) -> dict:
    """把响应体解析成 dict。"""
    return json.loads(text)


@pytest.fixture()
def server(tmp_path: Path):
    """隔离工作区上的 HTTP 服务器。"""
    workspace = tmp_path / "ws"
    workspace.mkdir()
    with _Server(workspace) as base:
        yield base


def test_static_whitelist_serves_only_ui_assets(server: str) -> None:
    """只放行 index.html / app.css / app/*.js；其它路径不暴露源码。"""
    status, headers, text = _request(server, "GET", "/")
    assert status == 200 and "text/html" in headers["content-type"]
    assert 'id="chat-input"' in text
    # P0-4：发送前隐私弹窗已移除，HTML 里不许再出现（防止被合并回来）
    assert 'id="privacy"' not in text
    status, headers, text = _request(server, "GET", "/app.css")
    assert status == 200 and "text/css" in headers["content-type"]
    status, headers, text = _request(server, "GET", "/app/main.js")
    assert status == 200 and "javascript" in headers["content-type"]
    status, _, text = _request(server, "GET", "/app/../service.py")
    assert "class LocalService" not in text


def test_notes_crud_over_http(server: str) -> None:
    """POST 建笔记 -> GET 列表 -> PATCH 改 md -> DELETE 真删。"""
    status, _, text = _request(server, "POST", "/api/notes", {"title": "HTTP 笔记"})
    assert status == 200
    created = _json(text)
    assert created["ok"] is True
    note_id = created["note"]["meta"]["id"]
    listed = _json(_request(server, "GET", "/api/notes")[2])
    assert [note["id"] for note in listed["notes"]] == [note_id]
    patched = _json(_request(server, "PATCH", "/api/notes/" + note_id, {"task": "# 改过\n"})[2])
    assert patched["ok"] is True and patched["note"]["tabs"]["task"] == "# 改过\n"
    deleted = _json(_request(server, "DELETE", "/api/notes/" + note_id)[2])
    assert deleted["ok"] is True
    assert _json(_request(server, "GET", "/api/notes")[2])["notes"] == []


def test_edges_zones_and_permission_over_http(server: str) -> None:
    """HTTP 上建两条笔记 + 只读方框，越权写返回 ok:false + denied。"""
    a = _json(_request(server, "POST", "/api/notes", {"title": "A"})[2])["note"]["meta"]["id"]
    b = _json(_request(server, "POST", "/api/notes", {"title": "B"})[2])["note"]["meta"]["id"]
    edge = _json(_request(server, "POST", "/api/edges", {"from": a, "to": b, "mode": "auto"})[2])
    assert edge["ok"] is True
    zone = _json(_request(server, "POST", "/api/zones", {"name": "只读", "capability": "readonly", "members": [b]})[2])
    assert zone["ok"] is True
    denied = _json(_request(server, "PATCH", "/api/notes/" + b, {"task": "x"})[2])
    assert denied["ok"] is False and denied["denied"] is True
    probe = _json(_request(server, "POST", "/api/capability/check", {"note_id": b, "action": "write_note"})[2])
    assert probe["permission"]["allowed"] is False


def test_graph_and_flow_endpoints(server: str) -> None:
    """graph 可由真相重建；flows/plan 与 stop 端点可用。"""
    a = _json(_request(server, "POST", "/api/notes", {"title": "A"})[2])["note"]["meta"]["id"]
    b = _json(_request(server, "POST", "/api/notes", {"title": "B"})[2])["note"]["meta"]["id"]
    _request(server, "POST", "/api/edges", {"from": a, "to": b, "mode": "auto"})
    graph = _json(_request(server, "GET", "/api/graph")[2])
    assert graph["ok"] is True and graph["source"] == "rebuilt-from-truth"
    assert graph["graph"]["stats"]["notes"] == 2
    plan = _json(_request(server, "POST", "/api/flows/plan", {"start": a})[2])
    assert plan["ok"] is True and plan["plan"]["chain"] == [a, b]
    stopped = _json(_request(server, "POST", "/api/flows/stop", {"stopped": True})[2])
    assert stopped["state"]["stopped"] is True
    refused = _json(_request(server, "POST", "/api/flows/run", {"start": a, "runner": "stub"})[2])
    assert refused["ok"] is False and refused["refused"] is True


def test_encoded_edge_id_patch_and_delete(server: str) -> None:
    """箭头 id 含 '->'，前端会 encodeURIComponent；路由必须解码后才能 PATCH/DELETE。"""
    a = _json(_request(server, "POST", "/api/notes", {"title": "A"})[2])["note"]["meta"]["id"]
    b = _json(_request(server, "POST", "/api/notes", {"title": "B"})[2])["note"]["meta"]["id"]
    edge = _json(_request(server, "POST", "/api/edges", {"from": a, "to": b, "mode": "manual"})[2])["edge"]
    from urllib.parse import quote

    encoded = quote(edge["id"], safe="")
    patched = _json(_request(server, "PATCH", "/api/edges/" + encoded, {"mode": "auto"})[2])
    assert patched["ok"] is True and patched["edge"]["mode"] == "auto"
    removed = _json(_request(server, "DELETE", "/api/edges/" + encoded)[2])
    assert removed["ok"] is True and removed["removed"] is True


def test_unknown_api_returns_structured_error(server: str) -> None:
    """未知端点也返回 ok:false 的 JSON（前端四态不许白屏）。"""
    status, headers, text = _request(server, "GET", "/api/does-not-exist")
    assert status == 200 and "application/json" in headers["content-type"]
    assert _json(text)["ok"] is False
