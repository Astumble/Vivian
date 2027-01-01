from pathlib import Path

from vivian_agent.extensions.agents.vivian import memory_for


MODEL = Path(__file__).resolve().parents[2] / "models/bge-small-zh-v1.5"


def memory(root, provider, workspace="demo"):
    from vivian_agent.application.memory_v7.semantic import semantic_registry
    return memory_for(root / "home", root / workspace, registry=semantic_registry(provider))


def test_whole_and_fragment_index_reopens_without_importing_history(tmp_path):
    from vivian_agent.application.memory_v7.semantic import LocalBGE
    port = LocalBGE(MODEL)
    m = memory(tmp_path, port)
    memory_for(tmp_path / "home", tmp_path / "demo").record("old", "早期记录", "本地旧数据")
    question, answer = "项目测试", "水果成熟。首字延迟约两秒。"
    m.record("new", question, answer)
    assert m.vector_info("new")["fragments"] >= 3
    reopened = memory(tmp_path, port)
    hits, _ = reopened.recall("等多久开始冒字", "")
    assert hits[0]["id"] == "new" and hits[0]["summary"] == "首字延迟约两秒"
    assert hits[0]["evidence"]["span"] == [5, 13]
    assert "水果" not in hits[0]["summary"]
    assert not memory(tmp_path, port, "other").recall("等多久开始冒字", "")[0]
    assert m.vector_info("old") is None


def test_feedback_and_retract_personal_space(tmp_path):
    from vivian_agent.application.memory_v7.semantic import LocalBGE
    m = memory(tmp_path, LocalBGE(MODEL))
    for key, answer in [("x", "首字延迟两秒"), ("y", "首字延迟三秒"), ("z", "首字延迟一秒")]:
        m.record(key, "首字延迟", answer)

    def scores():
        hits, _ = m.recall("首字延迟", "")
        return {h["id"]: h["routes"]["personal"] for h in hits}
    before = scores()
    event = m.feedback("x", "z", "y", source="user")
    after = scores()
    assert after["z"] - after["y"] > before["z"] - before["y"]
    assert m.trace["personal_dimension"] == 128
    m.retract(event)
    assert scores() == before


def test_privacy_stale_model_and_reindex(tmp_path):
    from vivian_agent.application.memory_v7.semantic import LocalBGE
    m = memory(tmp_path, LocalBGE(MODEL))
    m.record("p", "首字延迟", "不要上传", privacy=3)
    assert m.vector_info("p") is None
    m.record("x", "首字延迟", "两秒")
    m.learn("x", dict(summary="首字延迟两秒", concepts=["冒字"], importance=.5, links=[]))
    assert m.vector_info("x")["version"] == 1
    m.undo("x")
    assert m.vector_info("x")["version"] == 2
    missing = memory(tmp_path, LocalBGE(tmp_path / "absent"))
    hits, _ = missing.recall("首字延迟", "")
    assert [h["id"] for h in hits] == ["x"] and missing.trace["engine"] == "sparse"


def test_space_delimited_topic_list_retains_local_evidence(tmp_path):
    from vivian_agent.application.memory_v7.semantic import LocalBGE
    m = memory(tmp_path, LocalBGE(MODEL))
    m.record("review", "收到任务审批请求 等待用户确认", "")
    m.record("speed", "本地推理速度 首字延迟 生成吞吐量", "")
    hits, _ = m.recall("等多久开始冒字", "")
    assert hits and hits[0]["id"] == "speed"
    assert hits[0]["summary"] == "首字延迟"
    assert hits[0]["evidence"]["span"] == [7, 11]
    assert m.vector_info("speed")["fragments"] == 3
    m.record("separate", "音画同步 语音转写 字幕时间轴", "")
    assert m.vector_info("separate")["fragments"] == 3
    assert m.vector_info("review")["fragments"] == 1
