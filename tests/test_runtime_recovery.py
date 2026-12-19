"""离线回合的恢复、审批落盘与重复提交。"""
from uuid import uuid4
import pytest
from vivian_agent.bootstrap.turns import TurnService
from vivian_agent.workbench.api import WorkbenchService


@pytest.fixture
def setup(tmp_path):
    wb = WorkbenchService(tmp_path)
    note = wb.create_note({"title": "test"})["note"]["meta"]["id"]
    request = dict(agent="audit", note_id=note, confirm=True, prompt="private-value", idempotency_key=str(uuid4()))

    def audit(job, req):
        job.emit("TextDelta", text="partial")
        job.tools.call(job, "count_chars", {"text": req["prompt"]})

    wb.turns.register("audit", "audit", audit)
    yield wb.turns, request
    wb.turns.shutdown()


@pytest.mark.parametrize("choice", ["allow", "deny", "cancelled"])
def test_runtime_recovery_decisions(setup, choice):
    service, request = setup
    note = request["note_id"]
    assert service.latest(note) is None
    key = service.start(request)["turn_id"]
    rt = service.active(key)
    events = []
    for event in rt.stream(key):
        events.append(event)
        if event["type"] != "ApprovalRequested":
            continue
        call = event["data"]["tool_call_id"]
        assert service.latest(note)["pending"]["tool_call_id"] == call
        disk = service.store.lookup(key)
        assert disk["status"] == "waiting" and not disk["text"] and disk["pending"] is None
        assert "private-value" not in str(disk)
        detached = TurnService(service.wb)
        recovered = detached.latest(note)
        assert recovered["status"] == "interrupted" and not recovered["pending"]
        assert detached.start(request)["status"] == "interrupted"
        assert detached.active(key) is None
        with pytest.raises(ValueError, match="REQUEST_CONFLICT"):
            service.start(dict(request, idempotency_key=str(uuid4())))
        if choice == "cancelled":
            rt.cancel(key)
        else:
            rt.approve(key, call, choice)
            assert any(r.get("decision") == choice for r in service.store.lookup(key)["calls"])
    assert events[-1]["type"] == "TurnFinished"
    rows = service.store.lookup(key)["calls"]
    assert [r["decision"] for r in rows if r["type"] == "Approval"] == [choice]
    assert rows[1]["fingerprint"] == rows[2]["fingerprint"]
    assert [r["allowed"] for r in rows if r["type"] == "ToolResult"] == (
        [] if choice == "cancelled" else [choice == "allow"])


def test_runtime_recovery_failed_approval_write(setup, monkeypatch):
    service, request = setup
    key = service.start(request)["turn_id"]
    rt = service.active(key)
    for event in rt.stream(key):
        if event["type"] == "ApprovalRequested":
            with monkeypatch.context() as m:
                def fail(job):
                    raise OSError("test")
                m.setattr(service.store, "store", fail)
                with pytest.raises(OSError):
                    rt.approve(key, event["data"]["tool_call_id"], "allow")
            assert service.snapshot(key)["pending"]
            rt.cancel(key)
    assert service.snapshot(key)["status"] == "cancelled"
    assert not any(row.get("allowed") for row in service.store.lookup(key)["calls"])


def test_runtime_recovery_log_failure(setup, monkeypatch):
    service, request = setup
    def fail(*args):
        raise OSError("test")
    monkeypatch.setattr(service.wb.notes, "append_tab", fail)
    service.register("done", "done", lambda job, req: None)
    key = service.start(dict(request, agent="done"))["turn_id"]
    events = list(service.active(key).stream(key))
    saved = service.store.lookup(key)
    assert saved["status"] == "failed" and saved["seq"] == len(events)
    assert [e["type"] for e in events][-2:] == ["AgentError", "TurnFinished"]


def test_runtime_terminal_owned_by_service(setup):
    service, request = setup
    captured = []

    def run(job, req):
        captured.append(job)
        job.emit("TurnFinished", reason="completed")

    service.register("invalid", "demo", run)
    key = service.start(dict(request, agent="invalid"))["turn_id"]
    events = list(service.active(key).stream(key))
    assert [e["type"] for e in events] == ["TurnStarted", "AgentError", "TurnFinished"]
    assert events[-1]["data"]["reason"] == "failed"
    with pytest.raises(ValueError):
        captured[0].emit("TextDelta", text="late")
    assert service.snapshot(key)["seq"] == 3
