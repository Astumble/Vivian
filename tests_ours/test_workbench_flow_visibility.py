"""
P0-B：下游可见 —— GET /api/flows?to=&since= 的过滤口径（含 hops，供 B 的对话页插系统消息）。

所属层：测试（tests_ours）。
"""

from __future__ import annotations

import json
from pathlib import Path

from vivian_agent.workbench.api import WorkbenchService


def _service(tmp_path: Path) -> WorkbenchService:
    workspace = tmp_path / "ws"
    workspace.mkdir()
    return WorkbenchService(workspace, host_url="http://127.0.0.1:9")


def _write_flow(service: WorkbenchService, run_id: str, chain: list[str], stamp: str) -> None:
    record = {
        "id": run_id,
        "start": chain[0],
        "chain": chain,
        "kind": "chain",
        "status": "ok",
        "startedAt": stamp,
        "finishedAt": stamp,
        "hops": [
            {"index": index, "note_id": note_id, "title": "N" + str(index), "input_preview": "上游输出" + str(index), "output": "结果"}
            for index, note_id in enumerate(chain)
        ],
        "cost": {"tokens": 10, "usd": 0.0001},
    }
    path = service.flows.runs_dir / (run_id + ".json")
    path.write_text(json.dumps(record, ensure_ascii=False), encoding="utf-8")


def test_flows_filter_by_note_and_since(tmp_path: Path) -> None:
    service = _service(tmp_path)
    a = service.create_note({"title": "A"})["note"]["meta"]["id"]
    b = service.create_note({"title": "B"})["note"]["meta"]["id"]
    c = service.create_note({"title": "C"})["note"]["meta"]["id"]
    _write_flow(service, "flow-20261130-000001", [a, b], "2026-11-30T10:00:00Z")
    _write_flow(service, "flow-20261130-000002", [b, c], "2026-11-30T11:00:00Z")

    all_for_b = service.list_flows(to=b)
    assert all_for_b["ok"] is True
    assert {run["id"] for run in all_for_b["runs"]} == {"flow-20261130-000001", "flow-20261130-000002"}
    # 带 to 时必须保留 hops（前端要按 hop 插入"收到上游"消息）。
    assert all_for_b["runs"][0]["hops"][0]["note_id"] in (a, b)

    newer = service.list_flows(to=b, since="2026-11-30T10:30:00Z")
    assert [run["id"] for run in newer["runs"]] == ["flow-20261130-000002"]

    none = service.list_flows(to=b, since="2026-12-01T00:00:00Z")
    assert none["runs"] == []

    unrelated = service.list_flows(to="no-such-note")
    assert unrelated["runs"] == []


def test_full_flow_list_still_trims_hops(tmp_path: Path) -> None:
    service = _service(tmp_path)
    a = service.create_note({"title": "A"})["note"]["meta"]["id"]
    b = service.create_note({"title": "B"})["note"]["meta"]["id"]
    _write_flow(service, "flow-20261130-000003", [a, b], "2026-11-30T12:00:00Z")
    data = service.list_flows()
    assert data["ok"] is True
    assert data["runs"][0]["hop_count"] == 2
    assert "hops" not in data["runs"][0]
