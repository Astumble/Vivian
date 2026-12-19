"""在隔离目录中用同一个工作台用例验证三种记录实现。"""
import json
import pytest
from vivian_agent.infrastructure.storage import JsonRepository, MemoryRepository, SQLiteRepository
from vivian_agent.workbench.api import WorkbenchService


@pytest.fixture(params=["json", "memory", "sqlite"])
def sample(tmp_path, request):
    project = tmp_path / "project"
    database = tmp_path / "data"
    database.mkdir()
    repo = {"json": lambda: JsonRepository(project / ".fusion-workbench"), "memory": MemoryRepository,
            "sqlite": lambda: SQLiteRepository(database, create=True)}[request.param]()
    wb = WorkbenchService(project, repository=repo)
    yield wb, repo
    wb.turns.shutdown()


def test_structured_records_and_markdown(sample):
    wb, repo = sample
    a, b = [wb.create_note({"title": t})["note"]["meta"]["id"] for t in ("甲", "乙")]
    body = "## 示例\n\n  空格和符号 *α*"
    assert wb.patch_note(a, {"task": body})["ok"]
    assert (wb.root / "nodes" / a / "task.md").read_text("utf8") == body
    assert wb.create_edge({"from": a, "to": b, "mode": "manual"})["ok"]
    assert json.loads(repo.read("edges.json"))[0]["to"] == b
    zone = wb.create_zone({"name": "只读", "members": [a], "capability": "readonly"})["zone"]
    assert json.loads(repo.read(f"nodes/{a}/meta.json"))["zone_id"] == zone["id"]
    assert wb.patch_note(a, {"task": "change"})["denied"]
    assert wb.read_note(a)["note"]["tabs"]["task"] == body
    wb.notes.write_plugins(b, [{"name": "demo"}])
    assert wb.read_note(b)["note"]["plugins"][0]["name"] == "demo"
    if not isinstance(repo, JsonRepository):
        assert not (wb.root / "edges.json").exists()
        assert not list((wb.root / "nodes").glob("*/*.json"))
    assert wb.delete_note(b)["removed_edges"] == 1
    assert not any(k.startswith(f"nodes/{b}/") for k in repo.keys())
    assert json.loads(repo.read("edges.json")) == []
    assert all(not k.endswith(".md") for k in repo.keys())


def test_layout_graph_and_request_replay(sample):
    from uuid import uuid4
    from vivian_agent.ui.route_dispatch import get_resource, post_resource
    wb, repo = sample
    note = wb.create_note({"title": "demo"})["note"]["meta"]["id"]
    point = {"x": 1, "y": 2, "s": 1}
    for name, body in [("flow-layout", {"nodes": {note: point}, "view": point}),
                       ("sidebars", {"tree": 240}), ("edge-visibility", {"visible": False})]:
        url = "/api/ui/" + name
        assert post_resource(wb, url, body) == get_resource(wb, url, url)
    assert wb.graph()["graph"] == json.loads(repo.read("graph.json"))
    payload = dict(runner="stub", prompt="demo", confirm=True, request_id=str(uuid4()))
    first = wb.run_note(note, payload)
    assert first["ok"] and wb.run_note(note, payload) == first
    assert not wb.run_note(note, dict(payload, prompt="different"))["ok"]
    assert len(wb.list_flows()["runs"]) == 1
    assert wb.flows.read_run(first["run"]["id"])["status"] == "ok"
    assert wb.stop_flow({"stopped": True})["ok"] and wb.flows.stopped()
    assert wb.list_flows()["state"]["stopped"]
    assert len(repo.children("requests")) == 1
    assert len(repo.children("flows")) == 2
