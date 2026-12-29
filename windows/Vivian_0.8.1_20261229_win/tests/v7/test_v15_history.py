import pytest
from vivian_agent.application.memory import Memory


def test_distinct_bidirectional_edges_and_order(tmp_path):
    m = Memory(tmp_path / "h", "a")
    m.record("parent", "alpha", "", note="chat")
    m.record("task", "omega", "", parent="parent", note="other")
    m.record("follow", "beta", "", note="chat", previous="parent")
    m.record("branch", "gamma", "", parent="parent")
    assert m.history.neighbors("parent") == {
        "parent": None, "children": ["task", "branch"], "previous": None, "next": ["follow"]}
    assert m.history.neighbors("follow")["parent"] is None
    assert m.history.neighbors("task")["previous"] is None
    assert m.history.expand("omega") == ["task", "parent"]
    expected = ["parent", "task", "branch", "follow"]
    assert m.history.expand("alpha") == expected
    assert Memory(m.path, "a").history.expand("alpha") == expected
    assert Memory(m.path, "b").history.expand("alpha") == []
    assert Memory(m.path, "b", shared=["a"]).history.expand("alpha") == expected


def test_bad_links_roll_back_and_replay_rejects_cycle(tmp_path):
    from vivian_agent.application.memory_v7.history import replay_order
    m = Memory(tmp_path / "h", "a")
    m.record("base", "说明", "", note="chat")
    for kwargs in (dict(note="other", previous="base"), dict(previous="base"),
                   dict(parent="bad"), dict(previous="bad", note="chat")):
        with pytest.raises((KeyError, ValueError)):
            m.record("bad", "错误", "", **kwargs)
        with pytest.raises(KeyError):
            m.source("bad")
    with pytest.raises(KeyError):
        Memory(m.path, "b", shared=["a"]).record("x", "越权", "", parent="base")
    with pytest.raises(ValueError, match="CYCLE"):
        replay_order([("a", "b", None), ("b", None, "a")])
    assert replay_order([("c", "b", "a"), ("a", None, None), ("b", None, "a")]) == ["a", "b", "c"]


def test_read_operations_through_local_dispatch(tmp_path):
    from vivian import dispatch
    m = Memory(tmp_path / "db", "alpha")
    m.record("a", "端口", "配置 4173")
    m.record("b", "继续", "完成", parent="a")
    m.facts.put("a", "port", "4173", since="2026-01-01")
    assert dispatch(None, m, {"op": "neighbors", "id": "a"})["children"] == ["b"]
    assert dispatch(None, m, {"op": "facts", "name": "port"})[0]["value"] == "4173"
    assert dispatch(None, m, {"op": "segments", "id": "a"})[0]["message_id"] == "a/1"
    assert dispatch(None, m, {"op": "evidence", "id": "a"}) == {}
    assert dispatch(None, m, {"op": "vector_status"}) is None
    with pytest.raises(KeyError):
        dispatch(None, m, {"op": "job_status", "id": "unknown"})
