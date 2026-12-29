"""Exercise the public memory API against real temporary SQLite databases."""
import pytest
from vivian_agent.application.memory import Memory


def test_rebuild_keeps_feedback_and_sources(tmp_path):
    path = tmp_path / "a.db"
    m = Memory(path, "A")
    m.record("base", "鲸语口型", "本地服务")
    m.record("turn", "新决定", "确认", presented=m.search("鲸语"))
    m.learn("turn", dict(summary="驱动", importance=.9, concepts=["声音同步"],
                         links=[dict(id="base", score=.8)]))
    Memory(path, "B").record("separate", "鲸语", "不同服务")
    before = m.inspect("base")
    assert m.rebuild() == 2
    again = Memory(path, "A")
    assert again.inspect("base") == before
    assert "base" in {hit["id"] for hit in again.search("声音同步")}
    again.undo("turn")
    assert again.source("base")["messages"][0]["text"] == "鲸语口型"
    assert not again.search("声音同步")

def test_local_axes_degenerate_and_pca(tmp_path):
    m = Memory(tmp_path / "space.db", "A", engine="personal-v1")
    m.record("one", "alpha", "")
    assert m.space("one")["variance"] == []
    m.record("two", "beta", "", parent="one")
    m.record("three", "alpha", "", parent="one")
    node = m.space("one")
    assert len(node["point"]) == 128 and len(node["xyz"]) == 3
    assert len(node["variance"]) == 1 and node["variance"][0] > 0
    assert len(node["axes"][0]) == 128
    assert m.space("three")["xyz"] == pytest.approx(node["xyz"])
    with pytest.raises(KeyError):
        Memory(m.path, "B", engine="personal-v1").space("one")

def test_two_trees_reassign_without_changing_history(tmp_path):
    m = Memory(tmp_path / "a.db", "A", engine="personal-v1")
    m.record("sound", "语音合成", "音色")
    m.record("view", "模型渲染", "画布")
    m.record("both", "语音合成 模型渲染", "", parent="sound")
    prior = m.space("both")
    assert len(prior["branches"]) >= 2
    assert sum(prior["branches"].values()) == pytest.approx(1)
    m.record("next", "语音合成", "音色变化", presented=m.search("语音合成"))
    m.learn("next", dict(summary="语音合成", importance=1, concepts=["音色"],
                         links=[dict(id="both", score=1)]))
    assert m.space("both")["branches"] != prior["branches"]
    assert m.source("both")["parent"] == "sound"
    m.undo("next")
    assert m.source("both")["parent"] == "sound"

def test_adaptive_route_to_related_task_with_no_shared_words(tmp_path):
    path = tmp_path / "db"
    m = Memory(path, "A", engine="personal-v1")
    assert m.search("面部驱动") == []
    m.record("task", "面部驱动", "口型同步")
    m.record("child", "音频", "延迟修复", parent="task")
    Memory(path, "B").record("other", "面部驱动", "不同项目")
    hits = m.search("面部驱动")
    assert [h["id"] for h in hits] == ["task", "child"]
    assert hits[1]["routes"]["history"] > 0
    assert m.search("nonexistent_xyz") == []
    assert m.search("面部驱动", 0) == []
    assert Memory(path, "A").search("面部驱动")[0]["id"] == "task"
    assert m.search("音频")[1]["id"] == "task"

def test_feedback_teaches_unseen_route_reopens_and_reverts(tmp_path):
    path = tmp_path / "db"
    m = Memory(path, "A", engine="personal-v1")
    m.record("q", "启用助手", "需要授权")
    m.record("p", "permission", "consent")
    m.record("n", "dark", "mode")
    before = m.space("p")
    assert "p" not in {h["id"] for h in m.search("启用助手")}
    decision = m.feedback("q", "p", "n", source="user")
    fresh = Memory(path, "A", engine="personal-v1")
    assert fresh.space("p")["point"] != before["point"]
    assert fresh.space("q")["triplets"] == 1
    assert "p" in {h["id"] for h in fresh.search("启用助手")}
    assert "n" not in {h["id"] for h in fresh.search("启用助手")}
    with pytest.raises(KeyError):
        Memory(path, "B", shared=["A"]).retract(decision)
    fresh.retract(decision)
    assert m.space("p")["point"] == pytest.approx(before["point"])
    assert "p" not in {h["id"] for h in m.search("启用助手")}

def test_fact_conflicts_and_decay_do_not_erase_history(tmp_path):
    m = Memory(tmp_path / "x", "p", engine="personal-v1")
    m.record("old", "端口配置", "4173")
    m.record("new", "端口配置", "8123")
    m.classify("old", kind="temporary", fact="port")
    m.classify("new", kind="decision", fact="port")
    assert all(h["conflict"] for h in m.search("端口配置"))
    m.classify("new", kind="decision", fact="port", confirmed=True)
    assert [h["id"] for h in m.search("端口配置")] == ["new"]
    assert m.source("old")["messages"][1]["text"] == "4173"
    m.classify("new", kind="decision", fact="port")
    later = m.search("端口配置", as_of="2099-01-01")
    assert later[0]["id"] == "new" and later[1]["routes"]["freshness"] < .3

def test_history_privacy_covers_recent_and_sensitive_fields(tmp_path):
    m = Memory(tmp_path / "x", "A")
    m.record("public", "启动问题", "联系 person@example.com 再试")
    m.record("private", "启动问题", "原文仅限本地", note="x", privacy=3)
    m.record("credential", "启动问题", "API_KEY=FAKE_TEST_03")
    assert m.source("private")["messages"][1]["text"] == "原文仅限本地"
    with pytest.raises(KeyError):
        m.source("credential")
    hits, previous = m.recall("启动问题", "x")
    assert previous == "private" and [h["id"] for h in hits] == ["public"]
    assert "person@example.com" not in hits[0]["summary"]
    assert "person@example.com" in m.source("public")["messages"][1]["text"]

def test_durable_budget_reservations_and_backpressure(tmp_path):
    path = tmp_path / "x"
    m = Memory(path, "A")
    assert m.schedule("review", cost=4)["reason"] == "budget"
    assert m.schedule("train", busy=True)["reason"] == "busy"
    assert m.schedule("train")["allowed"]
    limits = dict(call=8, day=10, month=20)
    a = m.schedule("review", cost=7, limits=limits)
    assert a["allowed"]
    b = Memory(path, "B")
    assert not b.schedule("review", cost=5, limits=limits)["allowed"]
    with pytest.raises(KeyError):
        b.settle(a["reservation"], 1)
    m.settle(a["reservation"], 3)
    with pytest.raises(KeyError):
        m.settle(a["reservation"], 0)
    assert b.schedule("review", cost=7, limits=limits)["allowed"]
    assert not m.schedule("review", cost=1, limits=limits)["allowed"]

def test_research_is_isolated_and_activation_requires_approval(tmp_path):
    path = tmp_path / "lab.db"
    m = Memory(path, "A")
    m.record("root", "声音同步", "回放")
    m.record("leaf", "latency", "timeout", parent="root")
    report = m.experiment()
    assert report["dataset"] == "synthetic-v1"
    assert report["frontier"] and all(x["count"] == 16 for x in report["metrics"].values())
    assert "声音同步" not in str(report)
    assert [h["id"] for h in m.search("声音同步")] == ["root"]
    with pytest.raises(PermissionError):
        m.activate(report["id"], "personal-v1")
    with pytest.raises(KeyError):
        Memory(path, "B").activate(report["id"], "personal-v1", confirm=True)
    m.activate(report["id"], "personal-v1", confirm=True)
    assert Memory(path, "A").engine == "personal-v1"
    assert [h["id"] for h in m.search("声音同步")] == ["root", "leaf"]
    m.rollback(confirm=True)
    assert Memory(path, "A").engine == "sparse"
    assert m.source("leaf")["parent"] == "root"

def test_math_search_uses_a_bounded_principal_axis_tree(tmp_path):
    m = Memory(tmp_path / "s", "A", engine="personal-v1")
    for i in range(90):
        m.record(str(i), "session topic" + str(i), "memo")
    metrics = m.probe("session topic43 memo", k=5)
    assert metrics["exact"][0] == metrics["approx"][0] == "43"
    assert metrics["total"] == 90 and 0 < metrics["visited"] < 90
    assert 0 < metrics["recall"] <= 1
    assert metrics["levels"] > 1
    assert m.search("session topic43 memo")[0]["id"] == "43"

def test_widening_the_probe_recovers_full_neighborhood(tmp_path):
    m = Memory(tmp_path / "b", "A", engine="personal-v1")
    for i in range(100):
        m.record(str(i), f"topic{i%7} keyword{i}", f"event{i%11}")
    a = m.probe("topic4 keyword9", leaves=1)
    b = m.probe("topic4 keyword9", leaves=8)
    assert a["visited"] < b["visited"] == 100
    assert a["recall"] <= b["recall"] == 1
    assert b["exact"] == b["approx"]
    with pytest.raises(ValueError):
        m.probe("topic", leaves=0)

def test_adaptive_passages_find_late_evidence_without_extra_sessions(tmp_path):
    m = Memory(tmp_path / "db", "A", engine="personal-v1")
    text = ("引擎架构 " * 1050) + "\n\n音频缓冲区\n音频缓冲区的配置\n\nE5092 修复顺序"
    m.record("long", "设计报告", text)
    hits, _ = m.recall("E5092", "elsewhere")
    assert len(hits) == 1 and hits[0]["id"] == "long" and "修复顺序" in hits[0]["summary"]
    assert m.space("long")["passages"] >= 2
    assert len(m.search("音频缓冲区")) == 1
    m.rebuild()
    assert m.search("E5092")[0]["id"] == "long"
    assert m.source("long")["messages"][1]["text"] == text

def test_lab_reports_build_identity_and_safe_replay(tmp_path):
    m = Memory(tmp_path / "a", "A")
    result = m.experiment("interactive")
    assert result["build"] and result["stage"] == "E1"
    assert all(s["restored"] and s["private_blocked"] for s in result["metrics"].values())
    assert result["metrics"]["personal-v1"]["learned"]
    assert not result["metrics"]["sparse"]["learned"]
    with pytest.raises(ValueError):
        m.activate(result["id"], "unreviewed", confirm=True)
    assert m.engine == "sparse"

def test_note_followup_is_not_a_task_parent_and_cross_note_edge_rejected(tmp_path):
    m = Memory(tmp_path / "s", "a", engine="personal-v1")
    m.record("a", "声音同步", "服务", note="same")
    m.record("b", "延迟", "buffer", note="same", previous="a")
    assert m.source("b")["parent"] is None
    assert m.search("声音同步")[1]["routes"]["previous"] > 0
    with pytest.raises(ValueError):
        m.record("c", "wrong", "note", note="other", previous="a")
