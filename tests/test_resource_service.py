from types import SimpleNamespace
import pytest
from vivian_agent.bootstrap.resources import resources
from vivian_agent.application.resources import ResourceFailure
from vivian_agent.workbench.api import WorkbenchService


def test_resource_boundaries(tmp_path):
    wb = WorkbenchService(tmp_path)
    api = resources(SimpleNamespace(workbench=wb, usage=lambda: {}))
    assert api.execute("workspace")["count"] == 0
    a, b = [api.execute("createNote", data={"title": name})["note"]["meta"]["id"] for name in ("a", "b")]
    edge = {"from": a, "to": b}
    api.execute("createEdge", data=edge)
    for op, key, data, code in [
        ("createEdge", "", edge, "EDGE_DUPLICATE"),
        ("readNote", "unknown", {}, "NOTE_NOT_FOUND"),
        ("runNote", a, {"runner": "stub"}, "APPROVAL_REQUIRED"),
        ("patchNote", b, {"task": "draft", "base_text": "wrong"}, "NOTE_CONFLICT"),
        ("__dict__", "", {}, "NOT_FOUND"),
    ]:
        with pytest.raises(ResourceFailure) as exc:
            api.execute(op, key, data)
        assert exc.value.code == code
    assert not wb.flows.list_runs()
    assert "ok" not in api.execute("readNote", a)
    assert api.execute("listEdges")["edges"] == wb.edges.list()
