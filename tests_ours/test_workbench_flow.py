"""
串行数据流测试：走宿主 /turn 契约、写回 md、跳数/预算/环/急停/成本。

所属层：测试（tests_ours）。

说明：
  这里用一个**本地假宿主**（ThreadingHTTPServer 实现 /turn）来验证真实 HTTP 调用链，
  不调用模型、不花钱；生产路径的默认 turn_caller 就是 flows._host_turn。
"""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from vivian_agent.shared.errors import FlowRefused
from vivian_agent.workbench.api import WorkbenchService


class _FakeHost:
    """本地假宿主：实现 /turn，记录每次请求，返回固定文本与 usage。"""

    def __init__(self) -> None:
        self.calls: list[dict] = []
        outer = self

        class Handler(BaseHTTPRequestHandler):
            """最小 /turn 端点。"""

            def log_message(self, *args) -> None:  # noqa: D401 - 静默
                return

            def do_POST(self) -> None:  # noqa: N802
                """读 JSON，记一笔，回文本 + token。"""
                length = int(self.headers.get("content-length") or 0)
                payload = json.loads(self.rfile.read(length).decode("utf-8")) if length else {}
                outer.calls.append(payload)
                text = "echo:" + str(payload.get("text") or "")[:30]
                body = json.dumps(
                    {
                        "ok": True,
                        "generation": 1,
                        "elapsed_ms": 7,
                        "result": {
                            "text": text,
                            "tool_steps": 2,
                            "usage": {"input_tokens": 10, "output_tokens": 5, "cache_read_tokens": 1, "cache_write_tokens": 0, "cost_usd": 0.001},
                        },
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


def _service(tmp_path: Path, host_url: str) -> WorkbenchService:
    """隔离工作区 + 指向假宿主的工作台门面。"""
    workspace = tmp_path / "ws"
    workspace.mkdir()
    return WorkbenchService(workspace, host_url=host_url)


def _chain(service: WorkbenchService) -> list[str]:
    """建 3 篇可写笔记，A->B->C 全 auto。"""
    ids = [service.create_note({"title": name})["note"]["meta"]["id"] for name in ("A", "B", "C")]
    service.create_edge({"from": ids[0], "to": ids[1], "mode": "auto"})
    service.create_edge({"from": ids[1], "to": ids[2], "mode": "auto"})
    return ids


def test_serial_chain_runs_through_host_and_writes_md(tmp_path: Path) -> None:
    """A->B->C 串行跑通：两次 /turn、成本累计、下游 context.md 记录上游输出。"""
    with _FakeHost() as host_url:
        service = _service(tmp_path, host_url)
        ids = _chain(service)
        result = service.run_flow({"start": ids[0], "runner": "host"})
        assert result["ok"] is True
        run = result["run"]
        assert run["status"] == "ok"
        assert len(run["hops"]) == 3
        assert run["cost"]["tokens"] == 3 * (10 + 5 + 1)
        assert run["cost"]["usd"] == pytest.approx(0.003)
        assert run["simulated"] is False
        first = service.read_note(ids[1])["note"]
        second = service.read_note(ids[2])["note"]
        assert "上游" in first["tabs"]["context"]
        assert "echo:" in second["tabs"]["context"]
        assert "[flow" in first["tabs"]["log"]


def test_input_origin_writes_downstream_context(tmp_path: Path) -> None:
    """P0-1：对话触发的自动流转，首跳也要把上游文本写进下游 context.md（此前只有 log.md）。"""
    with _FakeHost() as host_url:
        service = _service(tmp_path, host_url)
        a = service.create_note({"title": "A 笔记"})["note"]["meta"]["id"]
        ids = [a, service.create_note({"title": "B 笔记"})["note"]["meta"]["id"]]
        service.create_edge({"from": a, "to": ids[1], "mode": "auto"})
        record = service.flows.run(ids[1], runner="host", input_override="A 的原始输出 42", input_origin="A 笔记")
        assert record["status"] == "ok"
        assert len(record["hops"]) == 1
        downstream = service.read_note(ids[1])["note"]
        assert "## 上游 A 笔记 的输出" in downstream["tabs"]["context"]
        assert "A 的原始输出 42" in downstream["tabs"]["context"]
        assert "[flow" in downstream["tabs"]["log"]


def test_cycle_blocks_auto_until_confirmed(tmp_path: Path) -> None:
    """R2.3：auto 环默认拒绝；二次确认后仍受跳数上限保护。"""
    with _FakeHost() as host_url:
        service = _service(tmp_path, host_url)
        ids = [service.create_note({"title": name})["note"]["meta"]["id"] for name in ("A", "B")]
        assert service.create_edge({"from": ids[0], "to": ids[1], "mode": "auto", "direction": "both"})["needs_cycle_confirm"] is True
        service.create_edge({"from": ids[0], "to": ids[1], "mode": "auto", "direction": "both", "confirm_cycle": True})
        refused = service.run_flow({"start": ids[0], "runner": "host"})
        assert refused["ok"] is False and refused["refused"] is True
        assert "环" in refused["error"]
        confirmed = service.run_flow({"start": ids[0], "runner": "host", "confirm_cycle": True})
        assert confirmed["ok"] is True
        assert len(confirmed["run"]["hops"]) <= 2


def test_estop_blocks_and_stops_running_chain(tmp_path: Path) -> None:
    """R2.4：急停按下后链路起不来；恢复后可以再跑。"""
    with _FakeHost() as host_url:
        service = _service(tmp_path, host_url)
        ids = _chain(service)
        service.stop_flow({"stopped": True})
        with pytest.raises(FlowRefused):
            service.flows.run(ids[0], runner="host")
        service.stop_flow({"stopped": False})
        assert service.run_flow({"start": ids[0], "runner": "host"})["ok"] is True


def test_max_hops_8_is_enforced(tmp_path: Path) -> None:
    """R2.1：链路超过 8 跳必须停，并如实记录 max_hops。"""
    with _FakeHost() as host_url:
        service = _service(tmp_path, host_url)
        ids = [service.create_note({"title": f"n{index}"})["note"]["meta"]["id"] for index in range(11)]
        for index in range(10):
            service.create_edge({"from": ids[index], "to": ids[index + 1], "mode": "auto"})
        plan = service.plan_flow({"start": ids[0]})["plan"]
        assert plan["hops"] == 8 and "最大跳数" in plan["refused"]
        result = service.run_flow({"start": ids[0], "runner": "host"})
        assert result["ok"] is True
        assert result["run"]["status"] == "max_hops"
        assert len(result["run"]["hops"]) == 8


def test_readonly_downstream_denies_flow(tmp_path: Path) -> None:
    """方框权限同样作用在数据流上：只读笔记不能被自动执行。"""
    with _FakeHost() as host_url:
        service = _service(tmp_path, host_url)
        ids = _chain(service)
        service.create_zone({"name": "只读区", "capability": "readonly", "members": [ids[1]]})
        result = service.run_flow({"start": ids[0], "runner": "host"})
        assert result["run"]["status"] == "denied"
        assert "权限拒绝" in result["run"]["stop_reason"]


def test_fork_is_refused_by_serial_contract(tmp_path: Path) -> None:
    """R5.1：M7 只支持串行；一个节点两条 auto 出边 => 拒绝规划。"""
    with _FakeHost() as host_url:
        service = _service(tmp_path, host_url)
        ids = [service.create_note({"title": name})["note"]["meta"]["id"] for name in ("A", "B", "C")]
        service.create_edge({"from": ids[0], "to": ids[1], "mode": "auto"})
        service.create_edge({"from": ids[0], "to": ids[2], "mode": "auto"})
        plan = service.plan_flow({"start": ids[0]})["plan"]
        assert plan["refused"] and "分叉" in plan["refused"]


def test_stub_runner_is_marked_simulated(tmp_path: Path) -> None:
    """离线演练不调宿主，但运行记录必须标 simulated，不能冒充真实模型输出。"""
    service = _service(tmp_path, "http://127.0.0.1:9")
    ids = _chain(service)
    result = service.run_flow({"start": ids[0], "runner": "stub"})
    assert result["ok"] is True
    assert result["run"]["simulated"] is True
    assert result["run"]["status"] == "ok"
