"""按同一口径核对单回合、链路和失败恢复。"""
import pytest
from vivian_agent.workbench.api import WorkbenchService


def test_records_and_partial_failure(tmp_path):
    service = WorkbenchService(tmp_path)
    note = service.create_note({"title": "sample"})["note"]["meta"]["id"]
    flows = service.flows
    one = flows.run_note(note, runner="stub", prompt="one")
    chain = flows.run(note, runner="stub", input_override="two")
    assert one["ok"] and chain["status"] == "ok"
    assert one["run"]["kind"] == "note" and chain["kind"] == "chain"
    assert one["run"]["hops"][0].keys() == chain["hops"][0].keys()
    assert one["run"]["cost"] is not chain["cost"]

    class Broken:
        def run_turn(self, request):
            raise RuntimeError("private-test-message")

    flows.adapters["broken"] = Broken()
    failure = flows.run_note(note, runner="broken", prompt="demo")
    assert not failure["ok"] and "private-test-message" not in failure["error"]
    with pytest.raises(RuntimeError):
        flows.run(note, runner="broken", input_override="demo")
    assert len([r for r in flows.list_runs() if r["status"] == "error"]) == 2
