"""公开记忆接口的检索、来源和更新约束。"""
import pytest
from vivian_agent.application.memory import Memory


def test_sources_and_scope(tmp_path):
    db = tmp_path / "memory.db"
    one = Memory(db, "alpha")
    one.record("a", "怎么启动鲸语？", "先启动本地动作服务。")
    one.record("b", "动作状态", "虚拟形象", parent="a")
    Memory(db, "beta").record("c", "鲸语端口", "4173")
    reloaded = Memory(db, "alpha")
    assert reloaded.search("启动鲸语")[0]["id"] == "a"
    assert reloaded.source("a")["messages"][1] == {"id": "a/1", "role": "assistant", "text": "先启动本地动作服务。"}
    assert reloaded.source("b")["parent"] == "a"
    assert all(hit["id"] != "c" for hit in reloaded.search("鲸语端口"))
    with pytest.raises(KeyError):
        reloaded.source("c")
    assert Memory(db, "alpha", shared=["beta"]).search("鲸语端口")[0]["id"] == "c"
    assert one.search("XYZ0000NoAnswer") == []

def test_model_adjusts_vectors_and_weights_once(tmp_path):
    memory = Memory(tmp_path / "a.db", "alpha")
    for key in ("old", "useful", "untouched"):
        memory.record(key, "鲸语启动", "资源管理")
    hits = memory.search("鲸语启动")
    memory.record("new", "鲸语启动时的声音同步", "已确认", presented=hits)
    before = memory.inspect("useful")
    untouched = memory.inspect("untouched")
    report = dict(summary="音画处理", concepts=["口型同步"], importance=0.8,
                  links=[dict(id="useful", score=1), dict(id="old", score=-0.8)])
    memory.learn("new", report)
    assert memory.inspect("new")["weight"] > 1
    assert memory.inspect("useful")["weight"] > 1 > memory.inspect("old")["weight"]
    assert memory.inspect("useful")["vector"] != before["vector"]
    assert memory.inspect("untouched") == untouched
    assert "useful" in [h["id"] for h in memory.search("口型同步")]
    assert memory.search("鲸语启动")[0]["id"] == "useful"
    assert memory.source("useful")["messages"][0]["text"] == "鲸语启动"
    with pytest.raises(ValueError):
        memory.learn("new", report)
    memory.undo("new")
    assert memory.inspect("useful")["vector"] == before["vector"]
    assert memory.inspect("useful")["weight"] == 1
    assert not memory.search("口型")
    assert memory.search("声音同步")[0]["id"] == "new"


@pytest.mark.parametrize("bad", [float("nan"), True, 1.5, "1"])
def test_bad_feedback_does_not_change_rank(tmp_path, bad):
    db = Memory(tmp_path / "index.db", "demo")
    db.record("n", "配置回归测试", "检查错误信息")
    before = db.inspect("n")
    with pytest.raises(ValueError):
        db.learn("n", dict(summary="摘要", importance=bad, concepts=[], links=[]))
    assert db.inspect("n") == before


def test_disallowed_and_stale_updates_roll_back(tmp_path):
    db = Memory(tmp_path / "index.db", "demo")
    db.record("a", "授权路径", "旧项目")
    db.record("b", "授权路径", "旧项目")
    hits = db.search("授权路径")
    for key in ("c", "d"):
        db.record(key, "权限", "拒绝", presented=hits)
    original = db.inspect("a")
    report = dict(summary="更新", importance=1, concepts=["相似性"],
                  links=[dict(id="a", score=-1), dict(id="unknown", score=1)])
    with pytest.raises(ValueError):
        db.learn("c", report)
    assert db.inspect("a") == original
    report["links"] = [dict(id="b", score=.7)]
    db.learn("d", report)
    report["links"].insert(0, dict(id="a", score=.5))
    with pytest.raises(ValueError):
        db.learn("c", report)
    assert db.inspect("a") == original


def test_undo_two_reviews_in_reverse(tmp_path):
    db = Memory(tmp_path / "index.db", "demo")
    db.record("n", "表情", "角色")
    for key in ["first", "second"]:
        db.record(key, "状态", "角色", presented=db.search("表情"))
        db.learn(key, dict(summary="更新", importance=1, concepts=["个性"],
                           links=[dict(id="n", score=1)]))
    with pytest.raises(ValueError):
        db.undo("first")
    db.undo("second")
    db.undo("first")
    assert db.inspect("n")["weight"] == 1


def test_global_learning_needs_write_scope(tmp_path):
    path = tmp_path / "index.db"
    a = Memory(path, "project-a")
    a.record("old", "Live2D", "模型动作")
    b = Memory(path, "project-b", shared=["project-a"])
    b.record("next", "Live2D", "物理", presented=b.search("Live2D"))
    report = dict(summary="动作", importance=.7, concepts=["physics"], links=[dict(id="old", score=1)])
    with pytest.raises(KeyError):
        b.learn("next", report)
    allowed = Memory(path, "project-b", writable=["project-a"])
    allowed.learn("next", report)
    assert a.inspect("old")["weight"] > 1
    assert a.search("physics")[0]["id"] == "old"
    with pytest.raises(KeyError):
        b.undo("next")
    allowed.undo("next")
    assert a.inspect("old")["weight"] == 1

