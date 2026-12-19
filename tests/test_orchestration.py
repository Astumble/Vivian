"""Exercise real LangGraph checkpoints without a network model or user data."""
import time
from uuid import uuid4

import pytest

from vivian_agent.workbench.api import WorkbenchService


@pytest.fixture
def graph(tmp_path):
    wb = WorkbenchService(tmp_path)
    a, b, c = [wb.create_note({"title": x})["note"]["meta"]["id"] for x in "ABC"]
    for dst in [b, c]:
        wb.edges.add({"from": a, "to": dst, "direction": "both", "mode": "manual"}, {a,b,c})
    steps = {i: dict(agent="stub", next="", match="", contains="", review=False) for i in [a,b,c]}
    steps[a].update(next=b, match=c, contains="离线演练")
    start = dict(action="start", request=uuid4().hex, confirm=True, plan=dict(entry=a, steps=steps, limit=4))
    yield wb, wb.turns.orchestration.command, start, a, b, c
    wb.turns.shutdown()


def wait(call, status):
    until = time.monotonic() + 35
    while time.monotonic() < until:
        row = call(dict(action="status"))["run"]
        if row["status"] == status:
            return row
        if not row["active"]:
            pytest.fail(str(row))
        time.sleep(.04)
    pytest.fail(str(row))


def decide(call, row, allow=True):
    return call(dict(action="decide", id=row["id"], token=row["pending"]["token"], allow=allow))


def test_path_and_resume(graph):
    wb, call, req, a, b, c = graph
    req["plan"]["steps"][c]["review"] = True
    call(dict(action="save", plan=req["plan"]))
    assert call({"action":"load"})["saved"] == req["plan"]
    original = wb.notes.read(a)["tabs"]["log"]
    first = call(req)["run"]
    assert call(req)["run"]["id"] == first["id"]
    row = wait(call,"waiting")
    assert row["current"] == c and row["history"][0]["matched"]
    decide(call,row)
    with pytest.raises(ValueError):
        decide(call,row)
    final = wait(call, "completed")
    assert [h["note"] for h in final["history"]] == [a,c]
    assert wb.notes.read(a)["tabs"]["log"] == original
    assert call(req)["run"]["id"] == first["id"]


def test_cycle_and_bound(graph):
    _, call, req, a, b, c = graph
    req["plan"]["steps"][a]["contains"] = "不存在的关键词"
    req["plan"]["steps"][b]["next"] = a
    with pytest.raises(ValueError, match="FLOW_CYCLE"):
        call(req)
    call(dict(req,cycle=True))
    result = wait(call,"stopped")
    assert [x["note"] for x in result["history"]] == [a,b,a,b]
    assert "上限" in result["message"]


@pytest.mark.parametrize("action", ["deny","cancel","stop","change"])
def test_guards(graph,action):
    wb, call, req, a, b, c = graph
    req["plan"]["steps"][a]["review"] = True
    call(req)
    row = wait(call,"waiting")
    if action == "deny":
        decide(call,row,False)
    elif action == "cancel":
        call(dict(action="cancel",id=row["id"]))
    elif action == "stop":
        wb.flows.set_stopped(True)
    else:
        wb.notes.append_tab(a, "task", "updated")
        decide(call,row)
    assert not wait(call,"stopped")["history"]


def test_tool_approval_and_runtime(graph):
    wb, call, req, a, b, c = graph
    req["plan"]["steps"][a]["agent"] = "fake"
    call(req)
    row = wait(call,"waiting")
    assert row["pending"]["kind"] == "step"
    decide(call,row)
    while (row := wait(call,"waiting"))["pending"]["kind"] != "tool":
        time.sleep(.02)
    assert row["pending"]["name"] == "count_chars"
    decide(call,row)
    assert wait(call,"completed")["history"][0]["note"] == a
    assert "Runtime/fake" in wb.notes.read(a)["tabs"]["log"]


def test_invalid_route_and_agent(graph):
    _, call, req, a, b, c = graph
    req["plan"]["steps"][b]["next"] = c
    with pytest.raises(ValueError, match="FLOW_REFUSED"):
        call(req)
    req["plan"]["steps"][b].update(next="", agent="raven-turn")
    with pytest.raises(ValueError,match="AGENT_NOT_FOUND"):
        call(req)


def test_revoke_link_at_interrupt(graph):
    wb, call, req, a, b, c = graph
    req["plan"]["steps"][a]["review"] = True
    call(req)
    row = wait(call,"waiting")
    wb.edges.save([])
    decide(call,row)
    assert not wait(call,"failed")["history"]


def test_decision_must_match_current_approval(graph):
    _,call,req,a,b,c = graph
    req["plan"]["steps"][a]["review"] = True
    call(req)
    row = wait(call,"waiting")
    with pytest.raises(ValueError,match="REQUEST_CONFLICT"):
        call(dict(action="decide",id=row["id"],token=uuid4().hex,allow=True))
    assert wait(call,"waiting")["pending"] == row["pending"]
    decide(call,row,False)
    assert not wait(call,"stopped")["history"]
