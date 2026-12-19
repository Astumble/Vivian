"""
每笔记切模型测试（M9 阶段 3）：模型目录、选择校验、meta/log 落盘、/turn 带上笔记模型、HTTP 路由。

所属层：测试（tests_ours）。
说明：
  不调用真实模型、不花钱：用临时 RAVEN_HOME 提供假 config.json，用本地假宿主记录 /turn 请求体。
  安全断言：GET /api/providers 的整个响应里不许出现 apiKey / sk- 明文。
"""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from vivian_agent.service import LocalService
from vivian_agent.ui import routes
from vivian_agent.workbench.api import WorkbenchService
from vivian_agent.workbench.models import label_of, provider_catalog, resolve_selection

_SECRET = "sk-test-secret-should-never-leak"
_CONFIG = {
    "providers": {
        "deepseek": {"apiKey": _SECRET, "models": ["deepseek/deepseek-flash", "deepseek/deepseek-pro"]},
        "nokey": {"apiKey": "", "models": ["nokey/local:7b"]},
    },
    "agents": {"defaults": {"provider": "deepseek", "model": "deepseek/deepseek-flash"}},
}


def _raven_home(tmp_path: Path, monkeypatch, config: dict | None = None) -> Path:
    """造一个假 RAVEN_HOME（含 config.json），并让被测代码从它读模型目录。"""
    home = tmp_path / "raven-home"
    home.mkdir()
    (home / "config.json").write_text(json.dumps(config or _CONFIG), encoding="utf-8")
    monkeypatch.setenv("RAVEN_HOME", str(home))
    return home


def _service(tmp_path: Path) -> WorkbenchService:
    """隔离工作区的工作台门面（笔记库/方框/存储都在临时目录里）。"""
    workspace = tmp_path / "ws"
    workspace.mkdir()
    return WorkbenchService(workspace)


class _RecordingHost:
    """本地假宿主：记录每次 /turn 的请求体，返回固定文本（不调用模型）。"""

    def __init__(self) -> None:
        self.calls: list[dict] = []
        outer = self

        class Handler(BaseHTTPRequestHandler):
            """最小 /turn 端点。"""

            def log_message(self, *args) -> None:  # noqa: D401 - 静默
                return

            def do_POST(self) -> None:  # noqa: N802
                length = int(self.headers.get("content-length") or 0)
                payload = json.loads(self.rfile.read(length).decode("utf-8")) if length else {}
                outer.calls.append(payload)
                body = json.dumps(
                    {"ok": True, "generation": 1, "elapsed_ms": 5, "result": {"text": "echo", "tool_steps": 0}}
                ).encode("utf-8")
                self.send_response(200)
                self.send_header("content-type", "application/json")
                self.send_header("content-length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.thread = threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)

    @property
    def url(self) -> str:
        """假宿主的地址（端口由 OS 分配，避免撞车）。"""
        return f"http://127.0.0.1:{self.server.server_address[1]}"

    def __enter__(self) -> "_RecordingHost":
        self.thread.start()
        return self

    def __exit__(self, *args) -> None:
        self.server.shutdown()


def test_catalog_never_leaks_api_key(tmp_path: Path, monkeypatch) -> None:
    """目录白名单：序列化结果里不许出现 apiKey / apiKeyList / 明文密钥。"""
    _raven_home(tmp_path, monkeypatch)
    catalog = provider_catalog(tmp_path)
    assert catalog["ok"] is True
    dump = json.dumps(catalog, ensure_ascii=False)
    assert "apiKey" not in dump
    assert _SECRET not in dump
    assert [item["slug"] for item in catalog["providers"]] == ["deepseek", "nokey"]
    assert catalog["default"] == {"provider": "deepseek", "model": "deepseek/deepseek-flash"}


def test_catalog_missing_config_reports_path(tmp_path: Path, monkeypatch) -> None:
    """反例：配置不存在时给 ok:false + 路径（前端渲染错误态，不白屏）。"""
    monkeypatch.setenv("RAVEN_HOME", str(tmp_path / "missing-home"))
    catalog = provider_catalog(tmp_path)
    assert catalog["ok"] is False
    assert "找不到 raven 配置" in catalog["error"]


def test_catalog_bad_json(tmp_path: Path, monkeypatch) -> None:
    """反例：配置不是合法 JSON 时结构化失败，不抛异常。"""
    home = tmp_path / "raven-home"
    home.mkdir()
    (home / "config.json").write_text("{ not json", encoding="utf-8")
    monkeypatch.setenv("RAVEN_HOME", str(home))
    catalog = provider_catalog(tmp_path)
    assert catalog["ok"] is False
    assert "raven 配置读不出来" in catalog["error"]


def test_resolve_selection_rules(tmp_path: Path, monkeypatch) -> None:
    """选择规则：空=跟随默认；只给一个=非法；未知 provider/model/无凭据都拒绝。"""
    _raven_home(tmp_path, monkeypatch)
    catalog = provider_catalog(tmp_path)
    assert resolve_selection(catalog, "", "")["ok"] is True
    assert resolve_selection(catalog, "deepseek", "")["ok"] is False
    assert resolve_selection(catalog, "", "deepseek/deepseek-flash")["ok"] is False
    assert resolve_selection(catalog, "nope", "x")["ok"] is False
    assert "没有这个 provider" in resolve_selection(catalog, "nope", "x")["error"]
    assert "没有配置模型" in resolve_selection(catalog, "deepseek", "deepseek/ghost")["error"]
    assert "没有可用凭据" in resolve_selection(catalog, "nokey", "nokey/local:7b")["error"]
    chosen = resolve_selection(catalog, "deepseek", "deepseek/deepseek-pro")
    assert chosen == {"ok": True, "provider": "deepseek", "model": "deepseek/deepseek-pro"}


def test_label_of() -> None:
    """空值标签显示"默认"，避免界面上出现空斜杠。"""
    assert label_of("", "") == "默认/默认"
    assert label_of("deepseek", "deepseek/deepseek-flash") == "deepseek/deepseek/deepseek-flash"


def test_set_note_model_persists_meta_and_logs(tmp_path: Path, monkeypatch) -> None:
    """切模型：meta.json 是真的模型，log.md 追加了切换记录。"""
    _raven_home(tmp_path, monkeypatch)
    service = _service(tmp_path)
    note_id = service.create_note({"title": "模型测试"})["note"]["meta"]["id"]
    result = service.set_note_model(note_id, {"provider": "deepseek", "model": "deepseek/deepseek-pro"})
    assert result["ok"] is True
    meta_file = tmp_path / "ws" / ".fusion-workbench" / "nodes" / note_id / "meta.json"
    meta = json.loads(meta_file.read_text(encoding="utf-8"))
    assert meta["provider"] == "deepseek"
    assert meta["model"] == "deepseek/deepseek-pro"
    assert "模型切换" in service.read_note(note_id)["note"]["tabs"]["log"]


def test_set_note_model_rejects_unknown_model(tmp_path: Path, monkeypatch) -> None:
    """反例：目录里没有这个模型 → ok:false，且 meta 一个字都不改。"""
    _raven_home(tmp_path, monkeypatch)
    service = _service(tmp_path)
    note_id = service.create_note({"title": "模型测试"})["note"]["meta"]["id"]
    result = service.set_note_model(note_id, {"provider": "deepseek", "model": "deepseek/ghost"})
    assert result["ok"] is False
    assert result["catalog"]["providers"]
    meta = service.read_note(note_id)["note"]["meta"]
    assert meta["provider"] == "" and meta["model"] == ""


def test_set_note_model_empty_means_follow_default(tmp_path: Path, monkeypatch) -> None:
    """空 provider+model = 跟随全局默认：清掉 meta 里的覆盖值。"""
    _raven_home(tmp_path, monkeypatch)
    service = _service(tmp_path)
    note_id = service.create_note({"title": "模型测试"})["note"]["meta"]["id"]
    service.set_note_model(note_id, {"provider": "deepseek", "model": "deepseek/deepseek-pro"})
    cleared = service.set_note_model(note_id, {"provider": "", "model": ""})
    assert cleared["ok"] is True
    assert cleared["selection"] == {"ok": True, "provider": "", "model": ""}
    meta = service.read_note(note_id)["note"]["meta"]
    assert meta["provider"] == "" and meta["model"] == ""


def test_set_note_model_denied_in_readonly_zone(tmp_path: Path, monkeypatch) -> None:
    """只读方框里的笔记不允许切模型（写 log 也要权限），且 meta 不变。"""
    _raven_home(tmp_path, monkeypatch)
    service = _service(tmp_path)
    note_id = service.create_note({"title": "只读笔记"})["note"]["meta"]["id"]
    service.create_zone({"name": "只读区", "capability": "readonly", "members": [note_id]})
    result = service.set_note_model(note_id, {"provider": "deepseek", "model": "deepseek/deepseek-pro"})
    assert result["ok"] is False and result["denied"] is True
    assert service.read_note(note_id)["note"]["meta"]["model"] == ""


def test_run_note_sends_note_model_to_host(tmp_path: Path, monkeypatch) -> None:
    """单笔记对话：/turn 请求体里带上这个笔记自己的 provider/model。"""
    _raven_home(tmp_path, monkeypatch)
    with _RecordingHost() as host:
        service = WorkbenchService(tmp_path / "ws", host_url=host.url)
        note_id = service.create_note({"title": "对话模型"})["note"]["meta"]["id"]
        service.set_note_model(note_id, {"provider": "deepseek", "model": "deepseek/deepseek-pro"})
        result = service.run_note(note_id, {"prompt": "你好", "confirm": True, "runner": "host"})
        assert result["ok"] is True
        assert result["model"] == "deepseek/deepseek-pro"
        assert result["provider"] == "deepseek"
        assert "echo" in service.read_note(note_id)["note"]["tabs"]["log"]
        assert "deepseek/deepseek-pro" in service.read_note(note_id)["note"]["tabs"]["log"]


def test_flow_hops_use_each_note_model(tmp_path: Path, monkeypatch) -> None:
    """串行链路每一跳都用它自己笔记的模型（不是全局默认）。"""
    _raven_home(tmp_path, monkeypatch)
    with _RecordingHost() as host:
        service = WorkbenchService(tmp_path / "ws", host_url=host.url)
        first = service.create_note({"title": "A"})["note"]["meta"]["id"]
        second = service.create_note({"title": "B"})["note"]["meta"]["id"]
        service.create_edge({"from": first, "to": second, "mode": "auto"})
        service.set_note_model(first, {"provider": "deepseek", "model": "deepseek/deepseek-flash"})
        service.set_note_model(second, {"provider": "deepseek", "model": "deepseek/deepseek-pro"})
        result = service.run_flow({"start": first, "runner": "host"})
        assert result["ok"] is True
        assert len(host.calls) == 2
        assert host.calls[0]["model"] == "deepseek/deepseek-flash"
        assert host.calls[1]["model"] == "deepseek/deepseek-pro"


def test_routes_expose_providers_without_key(tmp_path: Path, monkeypatch) -> None:
    """HTTP 契约：GET /api/providers 走 route，真返回里没有 apiKey。"""
    _raven_home(tmp_path, monkeypatch)
    service = LocalService(tmp_path / "ws")
    payload = routes.handle_get(service, "/api/providers")
    assert payload["ok"] is True
    assert "apiKey" not in json.dumps(payload, ensure_ascii=False)


def test_routes_post_note_model(tmp_path: Path, monkeypatch) -> None:
    """HTTP 契约：POST /api/notes/<id>/model 命中 set_note_model。"""
    _raven_home(tmp_path, monkeypatch)
    service = LocalService(tmp_path / "ws")
    note_id = service.workbench.create_note({"title": "路由"})["note"]["meta"]["id"]
    payload = routes.handle_post(service, f"/api/notes/{note_id}/model", {"provider": "deepseek", "model": "deepseek/deepseek-pro"})
    assert payload["ok"] is True
    assert payload["note"]["meta"]["model"] == "deepseek/deepseek-pro"
    missing = routes.handle_post(service, "/api/notes/" + note_id + "/model", {"provider": "x", "model": ""})
    assert missing["ok"] is False
