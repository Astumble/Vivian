from uuid import uuid4

from vivian_agent.service import LocalService
from vivian_agent.ui.routes import handle_get
from vivian_agent.workbench.api import WorkbenchService


class Echo:
    label = "复核助手"

    def __init__(self):
        self.requests = []

    def run_turn(self, request):
        self.requests.append(request)
        return {"ok": True, "text": "交付结果 " * 1800, "usage": {}, "elapsed_ms": 3}


def test_adapter_delivery_and_replay(tmp_path):
    example = Echo()
    local = LocalService(tmp_path, adapters={"example": example})
    service = local.workbench
    a, b = [service.create_note({"title": title})["note"]["meta"]["id"] for title in ("草稿", "复核")]
    assert service.create_edge({"from": a, "to": b})["ok"]
    assert {"id": "example", "label": "复核助手", "kind": "extension"} in handle_get(local, "/api/notes")["agents"]
    assert handle_get(local, f"/api/notes/{a}/outgoing")["edges"][0]["target_title"] == "复核"
    body = {"request_id": str(uuid4()), "prompt": "测试", "runner": "example", "follow_auto": True, "confirm": True}
    assert service.run_note(a, {**body, "request_id": str(uuid4()), "confirm": False})["needs_confirm"]
    assert not example.requests
    first = service.run_note(a, body)
    assert first["ok"] and first["auto"]["run"]["status"] == "ok"
    assert service.run_note(a, body) == first
    assert len(example.requests) == 2
    assert example.requests[0].session_id == "note:" + a
    assert first["auto"]["run"]["deliveries"][0]["from"] == a
    assert first["turn"]["text"] in service.notes.read(b)["tabs"]["context"]
    event, = [e for e in service.flows.activity.changes(-1)["events"] if e["kind"] == "context.saved"]
    assert event["note"] == b
    assert handle_get(local, f"/api/flows/deliveries?to={b}")["deliveries"] == [{**event["delivery"], "run": event["run"]}]
    restarted = WorkbenchService(tmp_path, adapters={"example": example})
    assert restarted.run_note(a, body) == first
    assert len(example.requests) == 2


def test_empty_output_does_not_report_a_delivery(tmp_path):
    class Empty:
        def run_turn(self, request):
            return {"ok": True, "text": ""}

    service = WorkbenchService(tmp_path, adapters={"empty": Empty()})
    a, b = [service.create_note({"title": title})["note"]["meta"]["id"] for title in ("A", "B")]
    assert service.create_edge({"from": a, "to": b, "mode": "auto"})["ok"]
    original = service.read_note(b)["note"]["tabs"]["context"]
    result = service.run_flow({"runner": "empty", "start": a})
    assert result["ok"] and result["run"]["status"] == "ok", result
    assert not service.flows.deliveries_for(b)
    assert all(e["kind"] != "context.saved" for e in service.flows.activity.changes(-1)["events"])
    assert service.read_note(b)["note"]["tabs"]["context"] == original


def test_editor_detects_external_change(tmp_path):
    service = WorkbenchService(tmp_path)
    note = service.create_note({"title": "编辑"})["note"]
    key = note["meta"]["id"]
    original = note["tabs"]["task"]
    assert service.patch_note(key, {"base_text": original, "task": "窗口一"})["ok"]
    assert service.patch_note(key, {"base_text": original, "task": "窗口二"})["conflict"]
    assert service.notes.read(key)["tabs"]["task"] == "窗口一"


def test_floating_editor_bootstrap_does_not_list_the_workspace(tmp_path, monkeypatch):
    local = LocalService(tmp_path, adapters={"example": Echo()})
    service = local.workbench
    note = service.create_note({"title": "浮窗"})["note"]["meta"]

    def unexpected():
        raise AssertionError("floating editor requested all notes or edges")

    monkeypatch.setattr(service.notes, "list_notes", unexpected)
    monkeypatch.setattr(service.edges, "list", unexpected)
    path = "/api/notes/" + note["id"]
    data = handle_get(local, path + "?view=editor")
    assert data["note"]["meta"]["id"] == note["id"]
    assert any(zone["id"] == note["zone_id"] for zone in data["zones"])
    assert any(agent["id"] == "example" for agent in data["agents"])
    assert "zones" not in handle_get(local, path)


def test_window_metadata_distinguishes_deleted_hidden_and_unreadable(tmp_path):
    local = LocalService(tmp_path)
    store = local.workbench.notes
    visible, hidden, unreadable, missing = [store.create(title=str(i))["meta"]["id"] for i in range(4)]
    local.workbench.patch_note(hidden, {"visibility": "hidden"})
    (store.note_dir(unreadable) / "meta.json").write_text("{", encoding="utf-8")
    store.delete(missing)
    response = handle_get(local, "/api/notes?windows=" + ",".join([visible, hidden, unreadable, missing]))
    assert response["missing"] == [missing]
    assert {row["id"]: row["hidden"] for row in response["notes"]} == {visible: False, hidden: True}

