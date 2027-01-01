"""In-process tests. The full QLocalServer check is in the inspector's test_vector_sync.py."""
from pathlib import Path
import json
import queue
import time

import numpy as np
import pytest

from native_app import inspector_feed
from native_app.inspector_vectors import VectorFeed, project
from native_app.local_memory import MemoryPanel
from vivian_agent.application.memory_v7.semantic import LocalBGE, semantic_registry
from vivian_agent.extensions.agents.vivian import memory_for
from vivian_agent.workbench.api import WorkbenchService


ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def work(tmp_path, monkeypatch):
    project_dir, home = tmp_path / "project", tmp_path / "memory"
    project_dir.mkdir()
    monkeypatch.setenv("VIVIAN_HOME", str(home))
    for key in ("VIVIAN_SHARED_PROJECTS", "VIVIAN_LEARNING_PROJECTS"):
        monkeypatch.delenv(key, raising=False)
    registry = semantic_registry(LocalBGE(ROOT / "models/bge-small-zh-v1.5"))
    wb = WorkbenchService(project_dir, memory_registry=registry)
    feed = inspector_feed.Feed("unit-only-no-pipe")
    feed.vectors = vectors = VectorFeed(feed)
    monkeypatch.setattr(inspector_feed, "_feed", feed)
    panel = MemoryPanel(wb)
    first, second = [wb.create_note(dict(kind="chat", title=title))["note"]["meta"]["id"]
                     for title in ("合成甲", "合成乙")]
    wb.create_note(dict(kind="note", title="普通笔记"))
    panel.request(dict(action="focus", note=first))
    assert not (home / "memory.sqlite").exists()
    feed.online = True
    vectors.connection(True)

    def snapshot(predicate):
        end = time.monotonic() + 5
        while time.monotonic() < end:
            try:
                packet = feed.pending.get(timeout=.1)
            except queue.Empty:
                continue
            assert packet["channel"] == "vector" and packet["phase"] == "snapshot"
            v = packet["values"]
            if predicate(v):
                return v
        pytest.fail("No matching vector snapshot")

    try:
        yield wb, home, panel, vectors, first, second, snapshot
    finally:
        feed.stop.set()
        vectors.connection(False)
        vectors.worker.join(2)
        assert not vectors.worker.is_alive()


def test_selection_and_stale_callbacks(work):
    wb, home, panel, vectors, first, second, snapshot = work
    start = snapshot(lambda v: len(v["chats"]) == 2)
    assert start["active"] and not start["nodes"] and not start["point"]
    assert not (home / "memory.sqlite").exists()
    m = memory_for(home, wb.workspace, registry=wb.memory_registry)
    token = vectors.search(m, first, 41)
    assert token and snapshot(lambda v: v["state"] == 3)["opid"] == 41
    panel.request(dict(action="focus", note=second))
    changed = snapshot(lambda v: v["active"] != start["active"])
    assert changed["active"] and changed["epoch"] > start["epoch"]
    vectors.result(token, [], [], "NO_INDEX", False, 1)
    assert vectors.state == 0 and vectors.search(m, first, 42) is None
    foreign = memory_for(home, wb.workspace.parent / "other", registry=wb.memory_registry)
    assert vectors.search(foreign, "", 43) is None
    vectors.connection(False)
    panel.request(dict(action="focus", note=first))
    vectors.connection(True)
    new = snapshot(lambda v: v["epoch"] > changed["epoch"])
    assert new["active"] == start["active"] and not new["point"]
    panel.request(dict(action="focus", note=None))
    assert snapshot(lambda v: not v["active"])["state"] == 0


def test_real_index_version_ownership_and_privacy(work):
    wb, home, panel, vectors, first, second, snapshot = work
    m = memory_for(home, wb.workspace, registry=wb.memory_registry)
    assert m.record("first", "测试架放在哪里", "在第三层的外侧。", note=first)
    assert m.record("next", "测试架有何标识", "安装有蓝色的标签。", note=first, previous="first")
    assert m.record("other", "红色架子在哪里", "在第二个区域。", note=second)
    assert m.record("private", "仅限本地", "私有记录", note=first)
    assert m.record("missing", "不同归属", "未关联工作台", note="absent")
    vectors.refresh(m)
    state = snapshot(lambda v: len(v["nodes"]) == 3 and all(len(n) == 8 for n in v["nodes"]))
    assert dict(state["chats"])[state["active"]] == 2
    following, = [row for row in state["nodes"] if row[2]]
    parent, = [row for row in state["nodes"] if row[0] == following[2]]
    assert following[1] == parent[1] == state["active"]
    with m.connect() as db:
        blob, = db.execute("SELECT value FROM v8_embedding WHERE source='next' AND message=-1").fetchone()
        xyz = project(np.frombuffer(blob, dtype="<f4"))
        assert xyz == following[5:]
        db.execute("UPDATE nodes SET version=version+1 WHERE id='next'")
        db.execute("UPDATE privacy SET level=3 WHERE id='other'")
    vectors.refresh(m)
    newer = snapshot(lambda v: len(v["nodes"]) == 2)
    missing = next(n for n in newer["nodes"] if n[0] == following[0])
    assert len(missing) == 5 and missing[3] == following[3]+1
    m.index_turn("next")
    vectors.refresh(m)
    restored = snapshot(lambda v: any(n[0] == missing[0] and len(n) == 8 for n in v["nodes"]))
    assert next(n for n in restored["nodes"] if n[0] == missing[0])[5:] == xyz
    with m.connect() as db:
        db.execute("UPDATE v8_embedding SET value=zeroblob(2048) WHERE source='next' AND message=-1")
    vectors.refresh(m)
    snapshot(lambda v: any(n[0] == missing[0] and len(n) == 5 for n in v["nodes"]))


def test_invalid_points_have_no_coordinates():
    assert project(np.zeros(512)) == []
    assert project(np.full(512, np.nan)) == []
    assert project(np.ones(128)) == []


def test_desktop_size_and_pending_turns(work):
    from vivian_agent.application.memory import Memory
    wb, home, panel, vectors, first, second, snapshot = work
    wb.notes.limit = 2048
    for i in range(65):
        last = wb.notes.create(kind="chat", title=f"合成观察组 {i}")["meta"]["id"]
    panel.request(dict(action="focus", note=last))
    vectors.refresh(wb)
    start = snapshot(lambda v: len(v["chats"]) == 67)
    assert start["active"] in dict(start["chats"])
    m = memory_for(home, wb.workspace, registry=wb.memory_registry)
    assert m.record("encoded", "合成试验架", "在观察区。", note=last)
    for i in range(1025):
        # The actual sparse write path intentionally leaves the derived index absent.
        assert Memory.record(m, f"pending-{i}", "合成条目", f"编号 {i}", note=first)
    vectors.refresh(m)
    frame = snapshot(lambda v: sum(n for _, n in v["chats"]) == 1026)
    assert len(frame["nodes"]) == 1024
    assert [n[1] for n in frame["nodes"] if len(n) == 8] == [start["active"]]
    assert len(json.dumps(frame).encode()) < 262144
    # Switching a truncated window must reselect its rows, even if no index changed.
    panel.selection.request({"note": first})
    active = snapshot(lambda v: v["active"] != start["active"] and len(v["nodes"]) == 1024)
    assert all(n[1] == active["active"] and len(n) == 5 for n in active["nodes"])
    panel.selection.request({"note": last})
    returned = snapshot(lambda v: v["active"] == start["active"])
    assert returned["nodes"][0][1] == start["active"] and len(returned["nodes"][0]) == 8


def test_intent_requires_current_eligible_draft(work):
    from native_app.interaction.attention import Drafts
    wb, home, panel, vectors, first, second, snapshot = work
    snapshot(lambda v: bool(v["active"]))
    source = Drafts(lambda tag: None)
    try:
        vectors.draft(source, "text", "仅限本地的合成输入")
        assert vectors.intent(source.model, "仅限本地的合成输入") is None
        source.semantic = False
        vectors.draft(source, "text", "合成测试输入")
        assert vectors.intent(source.model, "合成测试输入") is None
        source.semantic = True
        vectors.draft(source, "text", "合成测试输入")
        token = vectors.intent(source.model, "合成测试输入")
        assert token and vectors.intent(source.model, "另一条输入") is None
        panel.request(dict(action="focus", note=second))
        vectors.input_point(token, project(LocalBGE(ROOT / "models/bge-small-zh-v1.5").encode(
            ["合成测试输入"])[0]), 8, 1)
        assert vectors.state == 0 and vectors.point == []
    finally:
        source.close()


def test_invalid_search_never_opens_memory(work):
    _, home, panel, *_ = work
    for query in ("", " \r\n\t ", "　", None, "x" * 4001):
        with pytest.raises(ValueError, match="INVALID_QUERY"):
            panel.request({"action": "search", "query": query})
    assert not (home / "memory.sqlite").exists()


def test_focus_reuses_projected_rows_and_refreshes_after_revocation(work, monkeypatch):
    from native_app import inspector_vectors
    wb, home, panel, vectors, first, second, snapshot = work
    m = memory_for(home, wb.workspace, registry=wb.memory_registry)
    assert m.record("a", "标签的颜色", "蓝色", note=first)
    assert m.record("b", "球的形状", "圆形", note=second)
    vectors.refresh(m)
    current = snapshot(lambda v: len(v["nodes"]) == 2 and all(len(n)==8 for n in v["nodes"]))
    calls, listings = [], []
    original, list_notes = inspector_vectors._turns, wb.notes.list_notes

    def listed(*args, **kwargs):
        listings.append(True)
        return list_notes(*args, **kwargs)

    monkeypatch.setattr(wb.notes, "list_notes", listed)

    def counted(*args, **kwargs):
        calls.append(time.perf_counter())
        return original(*args, **kwargs)

    monkeypatch.setattr(inspector_vectors, "_turns", counted)
    latency = []
    for note in (second, first) * 16:
        start = time.perf_counter()
        panel.selection.request({"note": note})
        active = current["active"]
        current = snapshot(lambda v: v["active"] != active)
        latency.append((time.perf_counter() - start) * 1000)
        assert current["nodes"][0][1] == current["active"]
    for i in range(8):
        vectors.draft(None, "typing", "")
        snapshot(lambda v: v["state"] == 1)
        vectors.draft(None, "clear", "")
        snapshot(lambda v: v["state"] == 0)
    print("32 selection changes + 16 input events, SQL refreshes", len(calls),
          "ms median/p95", np.percentile(latency, [50, 95]).round(3).tolist())
    assert not calls and not listings
    with m.connect() as db:
        db.execute("UPDATE privacy SET level=3 WHERE id='a'")
    panel.request({"action": "focus", "note": second})
    frame = snapshot(lambda v: len(v["nodes"]) == 1)
    assert frame["nodes"][0][1] == frame["active"]
    assert len(calls) == 1 and not listings
    vectors.connection(False)
    vectors.connection(True)
    reconnect = snapshot(lambda v: v["epoch"] > frame["epoch"])
    assert len(reconnect["nodes"]) == 1
    assert len(calls) == 2 and len(listings) == 1


def test_selection_is_read_only_and_rejects_memory_actions(work):
    _, home, panel, vectors, first, second, snapshot = work
    start = snapshot(lambda v: v["active"])
    for payload in ({}, {"note": 3}, {"note": "../x"}, {"action": "search", "query": "x"},
                    {"note": second, "action": "compare"}, {"note": None, "query": "x"}):
        with pytest.raises(ValueError, match="INVALID_NOTE"):
            panel.selection.request(payload)
    assert vectors.selected == first
    assert panel.selection.request({"note": second}) == {"ok": True, "enabled": True}
    assert snapshot(lambda v: v["active"] != start["active"])["active"]
    assert panel.selection.request({"note": None})["ok"]
    assert snapshot(lambda v: not v["active"])["state"] == 0
    assert not (home / "memory.sqlite").exists()


def test_active_diagram_focus_roundtrip_does_not_open_another_pipe(work):
    wb, home, panel, vectors, first, second, snapshot = work
    root = snapshot(lambda v: v["active"] and len(v["chats"]) == 2)
    tab = WorkbenchService(wb.workspace / "A", memory_registry=wb.memory_registry)
    chat = tab.create_note(dict(kind="chat", title="标签内对话"))["note"]["meta"]["id"]
    child = MemoryPanel(tab, active=False)
    assert vectors.wb is wb and vectors.selected == first
    for i in range(2):
        assert child.selection.request({"note": chat})["enabled"]
        frame = snapshot(lambda v: v["active"] and len(v["chats"]) == 1 and v["epoch"]>root["epoch"])
        assert vectors.wb is tab and vectors.selected == chat
        assert panel.selection.request({"note": second})["enabled"]
        root = snapshot(lambda v: v["active"] and len(v["chats"]) == 2 and v["epoch"]>frame["epoch"])
        assert vectors.wb is wb and vectors.selected == second
    assert not (home / "memory.sqlite").exists()


def test_large_catalog_does_not_shrink_visible_node_window():
    from native_app.inspector_vectors import _Workspace
    w=_Workspace(None,None,'synthetic',1)
    w.chats={i:i for i in range(1,2049)}
    w.turns={i:i for i in range(1,1025)}
    w.counts={i:50 for i in w.chats}
    w.rows=[(i,i,0,1,[0.123456,-0.012345,0.223344]) for i in w.turns]
    frame={}
    w.fill(frame,None,None,None,{})
    assert len(frame['chats'])==2048 and len(frame['nodes'])==1024
    assert len(json.dumps(frame))<262144
