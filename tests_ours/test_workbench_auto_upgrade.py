"""
P0-D：勾选自动流转时，唯一的手动出边自动升级为 auto（并真的跑一跳）。

所属层：测试（tests_ours）。
"""

from __future__ import annotations

from pathlib import Path

from vivian_agent.workbench.api import WorkbenchService


def _service(tmp_path: Path) -> WorkbenchService:
    workspace = tmp_path / "ws"
    workspace.mkdir()
    return WorkbenchService(workspace, host_url="http://127.0.0.1:9")


def test_follow_auto_upgrades_single_manual_edge(tmp_path: Path) -> None:
    service = _service(tmp_path)
    a = service.create_note({"title": "A"})["note"]["meta"]["id"]
    b = service.create_note({"title": "B"})["note"]["meta"]["id"]
    edge = service.create_edge({"from": a, "to": b, "mode": "manual"})["edge"]

    result = service.run_note(a, {"prompt": "写个标题", "confirm": True, "runner": "stub", "follow_auto": True})
    assert result["ok"] is True
    auto = result["auto"]
    assert auto["ran"] is True
    assert auto["upgraded"] == edge["id"]
    assert auto["downstream"]["id"] == b

    rows = service.list_edges()["edges"]
    assert rows[0]["mode"] == "auto"
    context = service.read_note(b)["note"]["tabs"]["context"]
    assert "上游" in context and "A" in context
