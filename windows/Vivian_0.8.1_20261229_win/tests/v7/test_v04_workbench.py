"""Offline workbench turns with the SDK's loopback model as the only substitute."""
import json
import logging
from uuid import uuid4

import pytest

from qa.privacy import CASES, check_output
from test_commands_runtime import _Completion, _ModelServer
from test_workbench import configure, run_turn
from vivian_agent.extensions.agents.vivian import memory_for
from vivian_agent.workbench.api import WorkbenchService


def review_reply(summary="本地模拟评审", target=None):
    links = [{"id": target, "score": 1}] if target else []
    return _Completion(json.dumps(dict(summary=summary, concepts=[], importance=.7, links=links)))


def start(wb, note, prompt):
    result = wb.turns.start(dict(agent="vivian", note_id=note, prompt=prompt,
                                confirm=True, idempotency_key=str(uuid4())))
    return result["turn_id"]


def finish(wb, key):
    events = list(wb.turns.active(key).stream(key))
    assert events[-1]["type"] == "TurnFinished"
    state = wb.turns.snapshot(key)
    assert state["status"] == "completed"
    return state, events


def review_data(request):
    assert not request.get("tools")
    return json.loads(request["messages"][0]["content"])


@pytest.mark.parametrize("key", ["recent_private", "recent_email"])
def test_same_note_followup(tmp_path, monkeypatch, caplog, key):
    case = CASES[key]
    project = tmp_path / "alpha"
    with _ModelServer([_Completion(case.answer), _Completion("继续完成"), review_reply()]) as model:
        configure(monkeypatch, tmp_path, model)
        wb = WorkbenchService(project)
        first, _ = run_turn(wb, case.prompt)
        assert first["status"] == "completed"
        db = memory_for(tmp_path / "data", project)
        assert db.source(first["turn_id"])["messages"][1]["text"] == case.answer
        assert db.search("QZFOLLOWUP") == []
        monkeypatch.setenv("VIVIAN_LEARN", "1")
        caplog.clear()
        state, events = finish(wb, start(wb, first["note_id"], "QZFOLLOWUP"))
        assert state["memory"]["status"] == "learned"
        assert db.source(state["turn_id"])["previous"] == first["turn_id"]
        _, foreground, review = model.captured()
        check_output(case, foreground)
        check_output(case, review)
        sources = review_data(review)["sources"]
        assert [s["id"] for s in sources] == ([first["turn_id"]] if case.allowed else [])
        check_output(case, [state, events, caplog.text], require_allowed=False)


@pytest.mark.parametrize("key", ["engineering_excerpt", "postal_address", "private_summary", "summary_email"])
def test_history_in_real_request(tmp_path, monkeypatch, key):
    case = CASES[key]
    project = tmp_path / "alpha"
    with _ModelServer([_Completion("已查验")]) as model:
        configure(monkeypatch, tmp_path, model)
        wb = WorkbenchService(project)
        db = memory_for(tmp_path / "data", project)
        assert db.record(key, case.prompt, case.answer, privacy=case.minimum)
        if case.summary:
            db.learn(key, dict(summary=case.summary, concepts=[], importance=.5, links=[]))
        state, _ = run_turn(wb, case.prompt)
        assert state["status"] == "completed"
        assert state["memory"]["presented"] == ([key] if case.allowed else [])
        request, = model.captured()
        check_output(case, request)


@pytest.mark.parametrize("key", ["current_input", "current_private", "current_secret"])
def test_active_input_is_distinct_from_optional_review(tmp_path, monkeypatch, key):
    case = CASES[key]
    project = tmp_path / "alpha"
    with _ModelServer([_Completion(case.answer), review_reply()]) as model:
        configure(monkeypatch, tmp_path, model)
        monkeypatch.setenv("VIVIAN_LEARN", "1")
        state, _ = run_turn(WorkbenchService(project), case.prompt)
        assert state["status"] == "completed"
        foreground, *reviews = model.captured()
        assert case.prompt in json.dumps(foreground["messages"], ensure_ascii=False)
        db = memory_for(tmp_path / "data", project)
        if case.local_visible:
            source = db.source(state["turn_id"])
            assert [m["text"] for m in source["messages"]] == [case.prompt, case.answer]
        else:
            with pytest.raises(KeyError):
                db.source(state["turn_id"])
        if case.level >= 3:
            assert not reviews
            assert state["memory"]["status"] == ("indexed" if case.local_visible else "excluded")
        else:
            review, = reviews
            check_output(case, review)
            assert not review_data(review)["sources"]
            assert state["memory"]["status"] == "learned"


def test_rejected_review_does_not_echo_secret_in_events_or_logs(tmp_path, monkeypatch, caplog):
    case = CASES["unsafe_review"]
    project = tmp_path / "alpha"
    caplog.set_level(logging.DEBUG, logger="vivian_agent")
    with _ModelServer([_Completion("模拟完成"), review_reply(case.answer)]) as model:
        configure(monkeypatch, tmp_path, model)
        monkeypatch.setenv("VIVIAN_LEARN", "1")
        state, events = run_turn(WorkbenchService(project), case.prompt)
        assert state["status"] == "completed" and len(model.captured()) == 2
        assert state["memory"]["status"] == "indexed"
        assert state["memory"].get("memory_error") or state["memory"].get("review_error")
        db = memory_for(tmp_path / "data", project)
        assert db.search(case.forbidden[0]) == []
        check_output(case, [state, events, caplog.text, db.source(state["turn_id"]),
                            db.inspect(state["turn_id"]), model.captured()])


def share_source(tmp_path, monkeypatch, case):
    other = tmp_path / "beta"
    other.mkdir()
    owner = memory_for(tmp_path / "data", other)
    assert owner.record(case.id, case.prompt, case.answer)
    variable = "VIVIAN_SHARED_PROJECTS" if case.access == "read" else "VIVIAN_LEARNING_PROJECTS"
    monkeypatch.setenv(variable, str(other))
    monkeypatch.setenv("VIVIAN_LEARN", "1")
    return owner


@pytest.mark.parametrize("key", ["read_review", "write_review"])
def test_shared_sources_in_optional_review(tmp_path, monkeypatch, key):
    case = CASES[key]
    writable = case.access == "write"
    project = tmp_path / "alpha"
    reply = review_reply(target=key if writable else None)
    with _ModelServer([_Completion("完成"), reply]) as model:
        configure(monkeypatch, tmp_path, model)
        owner = share_source(tmp_path, monkeypatch, case)
        before = owner.inspect(key)
        assert memory_for(tmp_path / "data", project).source(key)["messages"][1]["text"] == case.answer
        state, _ = run_turn(WorkbenchService(project), case.prompt)
        assert state["status"] == "completed" and state["memory"]["status"] == "learned"
        assert state["memory"]["presented"] == [key]
        foreground, review = model.captured()
        # A read grant permits foreground recall only. The case markers govern review.
        if writable:
            check_output(case, foreground)
            assert owner.inspect(key)["weight"] > before["weight"]
        else:
            assert case.answer in json.dumps(foreground, ensure_ascii=False)
            assert owner.inspect(key) == before
        check_output(case, review)
        assert [s["id"] for s in review_data(review)["sources"]] == ([key] if writable else [])


@pytest.mark.parametrize("phase", ["before_review", "before_commit"])
def test_inflight_revocation(tmp_path, monkeypatch, phase):
    case = CASES["inflight_revoke"]
    project = tmp_path / "alpha"
    first = _Completion("完成", blocked=phase == "before_review")
    reply = review_reply(target=case.id)
    if phase == "before_commit":
        reply.release.clear()
    barrier = first if phase == "before_review" else reply
    with _ModelServer([first, reply]) as model:
        configure(monkeypatch, tmp_path, model)
        owner = share_source(tmp_path, monkeypatch, case)
        before = owner.inspect(case.id)
        wb = WorkbenchService(project)
        note = wb.create_note({"title": "撤权"})["note"]["meta"]["id"]
        key = start(wb, note, case.prompt)
        try:
            assert barrier.entered.wait(30)
            assert case.answer in json.dumps(model.captured()[-1], ensure_ascii=False)
            monkeypatch.delenv("VIVIAN_LEARNING_PROJECTS")
            with pytest.raises((KeyError, PermissionError)):
                memory_for(tmp_path / "data", project).source(case.id)
        finally:
            barrier.release.set()
        events = list(wb.turns.active(key).stream(key))
        assert events[-1]["type"] == "TurnFinished"
        if phase == "before_review":
            for request in model.captured()[1:]:
                check_output(case, request)
                assert not review_data(request)["sources"]
        if owner.inspect(case.id) != before:
            raise AssertionError(f"{case.id}: source changed after revocation")
