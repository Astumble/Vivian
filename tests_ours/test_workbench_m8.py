"""
M8 行为测试：单笔记对话回合（A1/B2）、自动流转（C3）、工作区节点（D3）、箭头显隐（C4）。

所属层：测试（tests_ours）。
"""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from vivian_agent.workbench.api import WorkbenchService


class _FakeHost:
    """本地假宿主：/turn 返回固定文本 + token usage（不花钱）。"""

    def __init__(self) -> None:
        self.calls: list[dict] = []
        outer = self

        class Handler(BaseHTTPRequestHandler):
            """最小 /turn 端点。"""

            def log_message(self, *args) -> None:  # noqa: D401
                return

            def do_POST(self) -> None:  # noqa: N802
                length = int(self.headers.get("content-length") or 0)
                payload = json.loads(self.rfile.read(length).decode("utf-8")) if length else {}
                outer.calls.append(payload)
                text = "agent:" + str(payload.get("text") or "")[:40]
                body = json.dumps(
                    {
                        "ok": True,
                        "result": {
                            "text": text,
                            "tool_steps": 1,
                            "usage": {"input_tokens": 12, "output_tokens": 6, "cache_read_tokens": 0, "cache_write_tokens": 0, "cost_usd": 0.0005},
                        },
                        "elapsed_ms": 9,
                    }
                ).encode("utf-8")
                self.send_response(200)
                self.send_header("content-type", "application/json")
                self.send_header("content-length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.thread = threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)

    def __enter__(self) -> str:
        self.thread.start()
        return f"http://127.0.0.1:{self.server.server_address[1]}"

    def __exit__(self, *args) -> None:
        self.server.shutdown()


def _service(tmp_path: Path, host_url: str = "http://127.0.0.1:9") -> WorkbenchService:
    workspace = tmp_path / "ws"
    workspace.mkdir()
    return WorkbenchService(workspace, host_url=host_url)


def test_run_note_requires_privacy_confirmation(tmp_path: Path) -> None:
    """A1：默认拒发（confirm=false 只返回预览，不调用宿主、不写 log）。"""
    with _FakeHost() as host_url:
        service = _service(tmp_path, host_url)
        note_id = service.create_note({"title": "A"})["note"]["meta"]["id"]
        gate = service.run_note(note_id, {"prompt": "你好", "confirm": False, "runner": "host"})
        assert gate["ok"] is False and gate["needs_confirm"] is True
        assert service.read_note(note_id)["note"]["tabs"]["log"].strip().endswith("只追加）")
        assert service.flows.totals()["runs"] == 0


def test_run_note_stub_persists_conversation_to_log(tmp_path: Path) -> None:
    """B2：单笔记回合（演练）把用户话与 agent 输出追加到 log.md；成本可见。"""
    service = _service(tmp_path)
    note_id = service.create_note({"title": "A"})["note"]["meta"]["id"]
    result = service.run_note(note_id, {"prompt": "写个标题", "confirm": True, "runner": "stub"})
    assert result["ok"] is True and result["simulated"] is True
    log = service.read_note(note_id)["note"]["tabs"]["log"]
    assert "**用户**：写个标题" in log
    assert "**agent**" in log
    assert result["run"]["cost"]["tokens"] > 0
    assert service.flows.totals()["runs"] == 1


def test_run_note_real_host_and_auto_follow(tmp_path: Path) -> None:
    """C2/C3：真实 /turn 契约 + 完成后自动流转到唯一 auto 下游。"""
    with _FakeHost() as host_url:
        service = _service(tmp_path, host_url)
        a = service.create_note({"title": "A"})["note"]["meta"]["id"]
        b = service.create_note({"title": "B"})["note"]["meta"]["id"]
        service.create_edge({"from": a, "to": b, "mode": "auto"})
        result = service.run_note(a, {"prompt": "开始", "confirm": True, "runner": "host", "follow_auto": True})
        assert result["ok"] is True
        assert result["auto"]["ran"] is True
        auto_run = result["auto"]["run"]
        assert auto_run["status"] == "ok"
        assert len(auto_run["hops"]) == 1  # 自动链路只有 B 一跳，输入来自 A 的输出
        assert result["auto"]["downstream"] == {"id": b, "title": "B"}
        note_b = service.read_note(b)["note"]
        assert "agent:" in note_b["tabs"]["log"]
        # P0-1 硬标准：B 的 context.md 必须出现 A 的文本（此前只有 log.md）
        assert "## 上游 A 的输出" in note_b["tabs"]["context"]
        assert "agent:# 你的任务" in note_b["tabs"]["context"]
        assert service.flows.totals()["runs"] == 2


def test_follow_auto_without_auto_edge_reports_reason(tmp_path: Path) -> None:
    """P0-1：多条手动线无法自动选下游时必须回可读原因（不许静默）。"""
    with _FakeHost() as host_url:
        service = _service(tmp_path, host_url)
        a = service.create_note({"title": "A"})["note"]["meta"]["id"]
        b = service.create_note({"title": "B"})["note"]["meta"]["id"]
        c = service.create_note({"title": "C"})["note"]["meta"]["id"]
        service.create_edge({"from": a, "to": b, "mode": "manual"})
        service.create_edge({"from": a, "to": c, "mode": "manual"})
        result = service.run_note(a, {"prompt": "开始", "confirm": True, "runner": "host", "follow_auto": True})
        assert result["ok"] is True
        auto = result["auto"]
        assert auto["ran"] is False and auto["reason"] == "manual-only"
        assert "自动流转" in auto["error"] and "manual" in auto["error"]
        # 没有 auto 边 => 不产生自动链路记录
        assert service.flows.totals()["runs"] == 1


def test_readonly_note_cannot_run_turn(tmp_path: Path) -> None:
    """R1：只读方框里的笔记不能对话/执行（服务端拒绝）。"""
    service = _service(tmp_path)
    note_id = service.create_note({"title": "C"})["note"]["meta"]["id"]
    service.create_zone({"name": "只读区", "capability": "readonly", "members": [note_id]})
    result = service.run_note(note_id, {"prompt": "越权", "confirm": True, "runner": "stub"})
    assert result["ok"] is False and result["denied"] is True
    assert "readonly" in result["error"]


def test_workspace_node_is_bottom_and_connected(tmp_path: Path) -> None:
    """D3：框选后指定文件夹 => 工作区节点在组内笔记最下端 + 与所有成员连接 + zone.paths 收窄。"""
    service = _service(tmp_path)
    workspace = tmp_path / "ws"
    a = service.create_note({"title": "A", "layout": {"x": 40, "y": 40, "w": 300, "h": 200, "z": 1}})["note"]["meta"]["id"]
    b = service.create_note({"title": "B", "layout": {"x": 40, "y": 280, "w": 300, "h": 200, "z": 2}})["note"]["meta"]["id"]
    zone = service.create_zone({"name": "研发区", "capability": "workspace", "members": [a, b]})["zone"]
    result = service.create_workspace_node(zone["id"], {"folder": "docs/teamA"})
    assert result["ok"] is True
    node = result["note"]["meta"]
    assert node["kind"] == "workspace" and node["folder"] == "docs/teamA"
    assert node["layout"]["y"] > 280 + 200  # 最下端
    edges = service.edges.list()
    pairs = {frozenset((edge["from"], edge["to"])) for edge in edges}
    assert frozenset((a, node["id"])) in pairs
    assert frozenset((b, node["id"])) in pairs
    assert all(edge["direction"] == "both" for edge in edges)
    zone_after = {item["id"]: item for item in service.list_zones()["zones"]}[zone["id"]]
    assert zone_after["paths"] == ["docs/teamA"]
    allowed = service.check_capability({"note_id": a, "action": "write_path", "path": "docs/teamA/report.md"})["permission"]
    denied = service.check_capability({"note_id": a, "action": "write_path", "path": "docs/other.md"})["permission"]
    assert allowed["allowed"] is True
    assert denied["allowed"] is False


def test_edge_hidden_can_be_toggled(tmp_path: Path) -> None:
    """C4：箭头 hidden 可开关（鼠标点隐藏 / 抽屉恢复的后端能力）。"""
    service = _service(tmp_path)
    a = service.create_note({"title": "A"})["note"]["meta"]["id"]
    b = service.create_note({"title": "B"})["note"]["meta"]["id"]
    edge = service.create_edge({"from": a, "to": b, "mode": "manual"})["edge"]
    hidden = service.update_edge(edge["id"], {"hidden": True})
    assert hidden["ok"] is True and hidden["edge"]["hidden"] is True
    assert service.list_edges()["edges"][0]["hidden"] is True
    shown = service.update_edge(edge["id"], {"hidden": False})
    assert shown["edge"]["hidden"] is False


def test_edge_sides_can_be_patched(tmp_path: Path) -> None:
    """F1：PATCH fromSide/toSide 必须真的落盘（此前白名单只有 mode/direction/hidden/maxHops，静默丢弃）。"""
    service = _service(tmp_path)
    a = service.create_note({"title": "A"})["note"]["meta"]["id"]
    b = service.create_note({"title": "B"})["note"]["meta"]["id"]
    edge = service.create_edge({
        "from": a, "to": b, "mode": "manual",
        "fromSide": "right", "toSide": "left",
    })["edge"]
    patched = service.update_edge(edge["id"], {"fromSide": "top"})
    assert patched["ok"] is True
    assert patched["edge"]["fromSide"] == "top"
    reread = service.list_edges()["edges"][0]
    assert reread["fromSide"] == "top" and reread["toSide"] == "left"
    bad = service.update_edge(edge["id"], {"toSide": "middle"})
    assert bad["ok"] is False and "toSide" in bad["error"]
    assert service.list_edges()["edges"][0]["toSide"] == "left"


def test_edge_sides_and_note_color_roundtrip(tmp_path: Path) -> None:
    """C2'/C6'：连接点锚点随 edges.json 持久化；颜色随 meta.json 持久化且只做 UI。"""
    service = _service(tmp_path)
    a = service.create_note({"title": "A"})["note"]["meta"]["id"]
    b = service.create_note({"title": "B"})["note"]["meta"]["id"]
    edge = service.create_edge({
        "from": a, "to": b, "mode": "manual",
        "fromSide": "right", "toSide": "left",
    })["edge"]
    assert edge["fromSide"] == "right" and edge["toSide"] == "left"
    reread = service.list_edges()["edges"][0]
    assert reread["fromSide"] == "right" and reread["toSide"] == "left"
    colored = service.patch_note(a, {"color": "purple"})
    assert colored["ok"] is True and colored["note"]["meta"]["color"] == "purple"
    bad = service.patch_note(a, {"color": "not-a-color"})
    assert bad["ok"] is True and bad["note"]["meta"]["color"] == ""
