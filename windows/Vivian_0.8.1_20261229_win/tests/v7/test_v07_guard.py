"""Host disclosure boundaries, synthetic data only."""
from vivian_agent.application.memory import Memory
from vivian_agent.extensions.agents.vivian import memory_for
from vivian_agent.workbench.api import WorkbenchService
from test_commands_runtime import _Completion, _ModelServer
from test_workbench import configure, run_turn


def test_minimal_history_and_address_in_derived_summary(tmp_path):
    db = Memory(tmp_path / "m.db", "alpha")
    db.record("a", "物流进度", "正在转运。另一事项另行通知")
    hits, _ = db.recall("物流进度", "n")
    assert "正在转运" in hits[0]["summary"] and "另一事项" not in str(hits)
    db.learn("a", dict(summary="正在转运，住址：虚构青云路88号", concepts=[], importance=.5, links=[]))
    hits, _ = db.recall("物流进度", "n")
    assert "正在转运" in hits[0]["summary"] and "青云路" not in str(hits)


def test_unpriced_loopback_never_gets_optional_review(tmp_path, monkeypatch):
    with _ModelServer([_Completion("已记录"), _Completion("unexpected")]) as model:
        configure(monkeypatch, tmp_path, model)
        monkeypatch.setenv("VIVIAN_LEARN", "1")
        monkeypatch.delenv("VIVIAN_REVIEW_MAX_MICRO", raising=False)
        state, _ = run_turn(WorkbenchService(tmp_path / "alpha"), "进度")
        assert len(model.captured()) == 1
        assert state["memory"]["review_skipped"] == "unknown_cost"


def test_note_context_is_filtered_before_model(tmp_path, monkeypatch):
    from uuid import uuid4
    project = tmp_path / "alpha"
    with _ModelServer([_Completion("完成")]) as model:
        configure(monkeypatch, tmp_path, model)
        wb = WorkbenchService(project)
        note = wb.create_note({"title": "plant07@example.invalid"})["note"]["meta"]["id"]
        wb.notes.append_tab(note, "context", "仅限本地 NOTESHADOW07")
        state = wb.turns.start(dict(agent="vivian", note_id=note, prompt="继续", confirm=True,
                                    idempotency_key=str(uuid4())))
        key = state["turn_id"]
        list(wb.turns.active(key).stream(key))
        request, = model.captured()
        assert "NOTESHADOW07" not in str(request) and "plant07" not in str(request)
        memory = memory_for(tmp_path / "data", project)
        assert [event.turn_id for event in memory.events()] == [key]
