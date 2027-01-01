"""Crash recovery at the real task store, v1 events and Memory boundary."""
from datetime import datetime, UTC
from types import SimpleNamespace

import pytest

from contracts.v1 import Scope, TurnCommitted
from vivian_agent.application.memory import Memory
from vivian_agent.application.memory_v7 import Context
from vivian_agent.application.memory_v7.journal import JournalMemory
from vivian_agent.infrastructure.turn_store import TurnStore


def context(root, project="demo"):
    scope = Scope(version="1", project_id=project, readable=(project,), writable=(project,),
                  privacy=2, policy_version="test", purpose="recall")
    return Context(root / "memory.sqlite", scope, {})


def turn(key="t1", *, event_id="e1", project="demo", note="n1", **links):
    return TurnCommitted(version="1", kind="turn", project_id=project, event_id=event_id,
                         turn_id=key, note_id=note, message_ids=(f"{key}/0", f"{key}/1"),
                         occurred_at=datetime(2026, 12, 27, tzinfo=UTC), **links)


def save(store, event, status="completed", answer="两秒"):
    state = dict(turn_id=event.turn_id, note_id=event.note_id, status=status, text=answer,
                 agent="vivian", calls=[], memory={"status": "pending"})
    store.store(SimpleNamespace(state=state, request={"idempotency_key": event.event_id}))


def test_restart_after_task_save_indexes_one_traceable_node(tmp_path):
    ctx, store, event = context(tmp_path), TurnStore(tmp_path), turn()
    writer = JournalMemory(ctx, store)
    writer.prepare(event, "首字延迟", "两秒")
    save(store, event)
    assert not Memory(ctx.database, "demo").search("首字延迟")

    restarted = JournalMemory(ctx, TurnStore(tmp_path))
    assert restarted.recover() == 1
    assert JournalMemory(ctx, store).recover() == 0
    assert [row["id"] for row in restarted.search("首字延迟")] == ["t1"]
    assert restarted.source("t1")["messages"] == [
        {"id": "t1/0", "role": "user", "text": "首字延迟"},
        {"id": "t1/1", "role": "assistant", "text": "两秒"}]
    assert restarted.events() == [event]


def test_index_committed_before_ack_preserves_later_learning(tmp_path):
    ctx, store, event = context(tmp_path), TurnStore(tmp_path), turn()
    JournalMemory(ctx, store).prepare(event, "首字延迟", "两秒")
    save(store, event)
    # Simulate the durable state at the second cut, including a later review.
    memory = Memory(ctx.database, "demo")
    memory.record("t1", "首字延迟", "两秒", note="n1")
    memory.learn("t1", dict(summary="首字延迟", importance=.9, concepts=["响应"], links=[]))
    learned = memory.inspect("t1")

    restarted = JournalMemory(ctx, store)
    assert restarted.recover() == 1
    assert restarted.recover() == 0
    assert restarted.inspect("t1") == learned
    assert [s["id"] for s in restarted.search("首字延迟")] == ["t1"]
    assert restarted.events() == [event]


def test_duplicate_retries_and_conflicts_before_and_after_ack(tmp_path):
    ctx, store, event = context(tmp_path), TurnStore(tmp_path), turn()
    writer = JournalMemory(ctx, store)
    save(store, event)
    for _ in range(2):
        assert writer.prepare(event, "首字延迟", "两秒")
        assert writer.prepare(event, "首字延迟", "两秒")
        for other, prompt, answer, kwargs in [
            (turn("other"), "首字延迟", "两秒", {}),
            (turn(event_id="other"), "首字延迟", "两秒", {}),
            (turn(note="other"), "首字延迟", "两秒", {}),
            (event, "首字延迟", "三秒", {}),
            (event, "修改", "两秒", {}),
            (event, "首字延迟", "两秒", {"privacy": 2}),
            (event, "首字延迟", "两秒", {"presented": [{"id": "x", "version": 1}]})]:
            with pytest.raises(ValueError, match="TURN_CONFLICT"):
                writer.prepare(other, prompt, answer, **kwargs)
        writer.recover()
    assert writer.events() == [event]
    assert writer.source("t1")["messages"][0]["text"] == "首字延迟"


def test_conflicting_legacy_index_is_never_acknowledged(tmp_path):
    ctx, store, event = context(tmp_path), TurnStore(tmp_path), turn()
    journal = JournalMemory(ctx, store)
    journal.prepare(event, "首字延迟", "两秒")
    save(store, event)
    Memory(ctx.database, "demo").record("t1", "首字延迟", "两秒", note="other")
    with pytest.raises(ValueError, match="TURN_CONFLICT"):
        journal.recover()
    assert journal.events() == []


@pytest.mark.parametrize("status", ["cancelled", "failed", "interrupted"])
def test_discard_terminal_failure_permanently(tmp_path, status):
    ctx, store, event = context(tmp_path), TurnStore(tmp_path), turn()
    writer = JournalMemory(ctx, store)
    writer.prepare(event, "首字延迟", "两秒")
    save(store, event, status=status)
    assert writer.recover() == 0
    assert not writer.prepare(event, "首字延迟", "两秒")
    save(store, event)
    assert JournalMemory(ctx, store).recover() == 0
    assert not writer.search("首字延迟")


def test_migrate_copy_and_restore_without_losing_original(tmp_path):
    from vivian_agent.application.memory_v7.journal.migrations import migrate_copy
    from vivian_agent.application.memory_v7.budget import BudgetLedger, Limits
    ctx = context(tmp_path)
    old = tmp_path / "old.sqlite"
    Memory(old, "demo").record("origin", "灯光设置", "深蓝")
    original = old.read_bytes()
    migrate_copy(old, ctx.database)
    with pytest.raises(FileExistsError):
        migrate_copy(old, ctx.database)
    assert JournalMemory(ctx, TurnStore(tmp_path)).source("origin")["messages"][1]["text"] == "深蓝"
    assert BudgetLedger(ctx.database, ctx.scope, Limits(2, 3, 4)).reserve("a", "review", maximum=1).allowed
    assert old.read_bytes() == original
    assert Memory(old, "demo").search("灯光")[0]["id"] == "origin"


def test_reopen_with_revoked_source_recovers_own_turn(tmp_path):
    ctx = context(tmp_path)
    granted = Context(ctx.database, ctx.scope.model_copy(update={"readable": ("demo", "beta")}), {})
    store = TurnStore(tmp_path)
    owner = Memory(ctx.database, "beta")
    owner.record("b", "设置", "文件")
    m = JournalMemory(granted, store)
    event = turn()
    m.prepare(event, "设置", "两秒", presented=m.search("设置"))
    save(store, event)
    restarted = JournalMemory(ctx, store)
    assert restarted.recover() == 1 and restarted.recover() == 0
    assert restarted.source(event.turn_id)["messages"][0]["text"] == "设置"
    with pytest.raises(KeyError):
        restarted.source("b")


def test_same_identifier_changed_to_excluded_content_is_a_conflict(tmp_path):
    writer = JournalMemory(context(tmp_path), TurnStore(tmp_path))
    writer.prepare(turn(), "普通请求", "两秒")
    with pytest.raises(ValueError, match="TURN_CONFLICT"):
        writer.prepare(turn(), "普通请求", "两秒", privacy=4)
