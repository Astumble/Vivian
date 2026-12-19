"""
P0-A：连线显隐三态 layer（normal / pinned / hidden）的契约、存储与旧数据迁移。

所属层：测试（tests_ours）。
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from vivian_agent.shared.errors import WorkbenchError
from vivian_agent.workbench import contract
from vivian_agent.workbench.api import WorkbenchService
from vivian_agent.workbench.edges import EdgeStore


def _service(tmp_path: Path) -> WorkbenchService:
    workspace = tmp_path / "ws"
    workspace.mkdir()
    return WorkbenchService(workspace, host_url="http://127.0.0.1:9")


def test_normalize_edge_defaults_to_normal_and_migrates_hidden() -> None:
    ids = {"a", "b"}
    assert contract.normalize_edge({"from": "a", "to": "b"}, ids)["layer"] == "normal"
    hidden = contract.normalize_edge({"from": "a", "to": "b", "hidden": True}, ids)
    assert hidden["layer"] == "hidden" and hidden["hidden"] is True
    pinned = contract.normalize_edge({"from": "a", "to": "b", "layer": "pinned"}, ids)
    assert pinned["layer"] == "pinned" and pinned["hidden"] is False


def test_normalize_edge_rejects_unknown_layer() -> None:
    with pytest.raises(WorkbenchError):
        contract.normalize_edge({"from": "a", "to": "b", "layer": "float"}, {"a", "b"})


def test_update_edge_layer_roundtrip_and_hidden_mirror(tmp_path: Path) -> None:
    service = _service(tmp_path)
    a = service.create_note({"title": "A"})["note"]["meta"]["id"]
    b = service.create_note({"title": "B"})["note"]["meta"]["id"]
    edge = service.create_edge({"from": a, "to": b})["edge"]
    assert edge["layer"] == "normal" and edge["hidden"] is False

    pinned = service.update_edge(edge["id"], {"layer": "pinned"})
    assert pinned["ok"] is True and pinned["edge"]["layer"] == "pinned"
    assert pinned["edge"]["hidden"] is False

    hidden = service.update_edge(edge["id"], {"layer": "hidden"})
    assert hidden["edge"]["layer"] == "hidden" and hidden["edge"]["hidden"] is True

    # 旧客户端仍传 hidden 布尔：必须映射回 layer（normal/hidden）。
    shown = service.update_edge(edge["id"], {"hidden": False})
    assert shown["edge"]["layer"] == "normal" and shown["edge"]["hidden"] is False
    assert service.list_edges()["edges"][0]["layer"] == "normal"


def test_update_edge_rejects_unknown_layer(tmp_path: Path) -> None:
    service = _service(tmp_path)
    a = service.create_note({"title": "A"})["note"]["meta"]["id"]
    b = service.create_note({"title": "B"})["note"]["meta"]["id"]
    edge = service.create_edge({"from": a, "to": b})["edge"]
    bad = service.update_edge(edge["id"], {"layer": "float"})
    assert bad["ok"] is False and "layer" in bad["error"]
    assert service.list_edges()["edges"][0]["layer"] == "normal"


def test_list_migrates_legacy_hidden_rows(tmp_path: Path) -> None:
    root = tmp_path / "ws" / ".fusion-workbench"
    root.mkdir(parents=True)
    legacy = [{"id": "a->b", "from": "a", "to": "b", "mode": "auto", "hidden": True}]
    (root / "edges.json").write_text(json.dumps(legacy), encoding="utf-8")
    rows = EdgeStore(root).list()
    assert rows[0]["layer"] == "hidden" and rows[0]["hidden"] is True
