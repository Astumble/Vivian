"""任务中止不得释放其他任务的资源或沿用已变更的权限。"""
import threading
from uuid import uuid4
import pytest
from vivian_agent.workbench.api import WorkbenchService


@pytest.mark.parametrize("operation", ["cancel", "shutdown"])
def test_runtime_io_interrupt(tmp_path, operation):
    wb = WorkbenchService(tmp_path)
    note = wb.create_note({})["note"]["meta"]["id"]
    started, stopped = threading.Event(), threading.Event()

    def run(job, request):
        with job.interruptible(stopped.set):
            started.set()
            stopped.wait(5)
            job.emit("TextDelta", text="too late")

    wb.turns.register("blocking", "offline", run)
    key = wb.turns.start(dict(agent="blocking", note_id=note, prompt="x", confirm=True,
                              idempotency_key=str(uuid4())))["turn_id"]
    rt = wb.turns.active(key)
    assert started.wait(3)
    if operation == "cancel":
        rt.cancel(key)
    else:
        wb.turns.shutdown()
    assert stopped.is_set()
    assert [e["type"] for e in rt.stream(key)] == ["TurnStarted", "TurnFinished"]
    assert wb.turns.snapshot(key)["text"] == ""


def test_runtime_approval_scope_changed(tmp_path):
    wb = WorkbenchService(tmp_path)
    note = wb.create_note({})["note"]["meta"]["id"]
    def run(job, req):
        job.tools.call(job, "count_chars", {"text": "fixture"})
    wb.turns.register("check", "check", run)
    key = wb.turns.start(dict(agent="check", note_id=note, prompt="q", confirm=True,
                              idempotency_key=str(uuid4())))["turn_id"]
    rt = wb.turns.active(key)
    for event in rt.stream(key):
        if event["type"] == "ApprovalRequested":
            assert wb.update_zone("zone-default", {"paths": ["other"]})["ok"]
            rt.approve(key, event["data"]["tool_call_id"], "allow")
    assert wb.turns.snapshot(key)["status"] == "failed"
    assert all(row["type"] != "ToolResult" for row in wb.turns.snapshot(key)["calls"])
