"""工作台旧路由在拆分后保持查询与资源边界。"""
import pytest
from vivian_agent.workbench.api import WorkbenchService
from vivian_agent.ui.route_dispatch import get_resource


@pytest.mark.parametrize("path", ["/api/edges", "/api/zones", "/api/flows", "/api/graph",
                                  "/api/ui/edge-visibility", "/api/ui/flow-layout", "/api/ui/sidebars"])
def test_resource(path, tmp_path):
    wb = WorkbenchService(tmp_path)
    assert get_resource(wb, path, path)["ok"]


def test_delivery_query(tmp_path):
    wb = WorkbenchService(tmp_path)
    note = wb.create_note({"title": "demo"})["note"]["meta"]["id"]
    path = "/api/flows/deliveries"
    assert not get_resource(wb, path, path)["ok"]
    assert get_resource(wb, path, path + "?to=" + note)["deliveries"] == []
    assert not get_resource(wb, "/api/flows/unknown", "")["ok"]


@pytest.mark.parametrize("reason", ["stopped", "max_hops", "budget", "error"])
def test_chain_limits(tmp_path, monkeypatch, reason):
    from vivian_agent.evolution.budget import BudgetExceeded, BudgetTracker
    wb = WorkbenchService(tmp_path)
    note = wb.create_note({"title": "demo"})["note"]["meta"]["id"]

    class Failed:
        def run_turn(self, request):
            return {"ok": False, "error": "simulated failure"}

    def exhaust(*args):
        raise BudgetExceeded("test budget")

    if reason == "stopped":
        state = iter([False, True])
        monkeypatch.setattr(wb.flows, "stopped", lambda: next(state))
    if reason == "budget":
        monkeypatch.setattr(BudgetTracker, "consume_api_call", exhaust)
    wb.flows.adapters["demo"] = Failed()
    record = wb.flows.run(note, runner="demo", input_override="test", max_hops=0 if reason == "max_hops" else 1)
    assert record["status"] == reason and record["finishedAt"]
    assert len(record["hops"]) == (1 if reason == "error" else 0)


def test_directory_truncates_visible_children_and_handles_failure(tmp_path, monkeypatch):
    from vivian_agent.workbench import files
    folder = tmp_path / "sample"
    folder.mkdir()
    for name in [".hidden", "a.md", "b.txt"]:
        (folder / name).touch()
    monkeypatch.setattr(files, "MAX_ENTRIES", 1)
    result = files.list_directory(tmp_path, "sample")
    assert result["truncated"] and [entry["name"] for entry in result["entries"]] == ["a.md"]

    def refuse(self):
        raise PermissionError("local-only")

    monkeypatch.setattr(type(folder), "iterdir", refuse)
    with pytest.raises(files.FilesError, match="PermissionError") as err:
        files.list_directory(tmp_path, "sample")
    assert "local-only" not in str(err.value)
