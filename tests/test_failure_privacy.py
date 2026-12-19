"""使用无效占位符核对意外异常的输出边界。"""
from vivian_agent.ui.shell import _Handler
from vivian_agent.workbench.api import WorkbenchService
import pytest


def test_request_failure():
    replies = []

    class Handler:
        def _json(self, payload, status):
            replies.append((payload, status))

    def fail():
        raise RuntimeError("private-demo-only")

    _Handler._dispatch(Handler(), fail)
    payload, status = replies[0]
    assert status == 500 and payload["ok"] is False
    assert "RuntimeError" in payload["error"]
    assert "private-demo-only" not in str(payload)


def test_chain_error_is_not_persisted_verbatim(tmp_path):
    class Invalid:
        def run_turn(self, request):
            raise RuntimeError("private-demo-only")

    service = WorkbenchService(tmp_path)
    note = service.create_note({"title": "sample"})["note"]["meta"]["id"]
    service.flows.adapters["invalid"] = Invalid()
    with pytest.raises(RuntimeError):
        service.flows.run(note, runner="invalid", input_override="local")
    record = service.flows.read_run(service.flows.list_runs()[0]["id"])
    assert record["status"] == "error" and record["finishedAt"]
    assert "private-demo-only" not in str(record)
