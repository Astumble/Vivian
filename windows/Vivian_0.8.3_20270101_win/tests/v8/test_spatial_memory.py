"""Disposable desktop memory, no provider, settings, user notes or tools."""
from pathlib import Path
import pytest

from vivian_agent.application.memory_v7.semantic import LocalBGE, semantic_registry
from vivian_agent.extensions.agents.vivian import memory_for


@pytest.fixture(scope="module")
def registry():
    return semantic_registry(LocalBGE(Path(__file__).resolve().parents[2] / "models/bge-small-zh-v1.5"))


@pytest.fixture
def memory(tmp_path, registry):
    return memory_for(tmp_path / "home", tmp_path / "demo", registry=registry)


def test_exact_identifier_and_recent_turn_do_not_cross_objects(memory):
    memory.record("match", "列车 AZ57381 的到达站为青石站。", "收到。", note="a")
    memory.record("wrong", "列车 AZ573810 的到达站为白松站。", "", note="b")
    memory.record("hidden", "列车 AZ57381 的到达站为雪山站。", "", privacy=3)
    hits, previous = memory.recall("列车 az57381 在哪下车？", "b")
    assert previous == "wrong"
    assert [h["id"] for h in hits] == ["match"]
    assert "青石站" in hits[0]["summary"] and hits[0]["evidence"]["message_id"] == "match/0"
    assert memory.recall("列车 AZ57382 的到达站？", "b")[0] == []
    assert memory.search("列车 AZ57382 的到达站？", sparse_only=True) == []


def test_flat_candidates_refresh_across_workbench_instances(memory, tmp_path, registry):
    for i in range(75):
        memory.record(f"b{i}", f"合成展板第{i}次使用蓝色背景。", "")
    hits = memory.search("展板底色")
    assert hits and memory.trace["index"]["turns"] == 75
    assert memory.trace["index"]["projected"] < 75
    other = memory_for(tmp_path / "home", tmp_path / "demo", registry=registry)
    other.record("000", "晚霞列车到站时间是明早七点半。", "")
    assert memory.search("晚霞列车何时到站？")[0]["id"] == "000"
    assert memory.trace["index"]["turns"] == 76
    memory.learn("000", dict(summary="晚霞列车", concepts=["到站"], importance=.5, links=[]))
    assert other.search("晚霞列车到站时间")[0]["version"] == 1
    memory.undo("000")
    assert other.search("晚霞列车到站时间")[0]["version"] == 2
    assert not memory_for(tmp_path / "home", tmp_path / "foreign", registry=registry).search("列车")


def test_feedback_is_local_and_reversible(memory):
    for key, text in (("p", "展板底色采用浅蓝。"), ("n", "展板底色采用浅绿。"),
                      ("a", "展板底色采用浅灰。"), ("u", "晚霞列车到站时间是七点。")):
        memory.record(key, text, "")

    def score():
        return next(h for h in memory.search("晚霞列车到站时间") if h["id"] == "u")["routes"]["personal"]

    baseline = score()
    event = memory.feedback("a", "p", "n", source="user")
    assert score() == baseline
    memory.search("展板底色")
    assert memory.trace["updates"] == 1 and memory.trace["stability"]["affected"] == 3
    assert memory.trace["stability"]["max_degrees"] > 0
    memory.retract(event)
    assert score() == baseline and memory.trace["stability"]["affected"] == 0


def test_coverage_beats_five_repeated_topics_and_does_not_cross_groups(memory):
    evidence = {"when": "青枝组定在周五下午出发。", "where": "青枝组在枫林广场集合。",
                "who": "青枝组由许越负责。"}
    for key, text in evidence.items():
        memory.record(key, text, "收到。", note=key)
    for i in range(6):
        memory.record(str(i), f"青枝组活动的时间、地点和负责人暂未填入第{i}版海报。", "", note="copies")
    memory.record("other", "青田组活动时间是周四，地点在东厅，负责人是伍星。", "", note="now")
    hits, _ = memory.recall("告诉我青枝组活动的时间、地点和负责人。", "now")
    assert set(evidence) <= {h["id"] for h in hits} and len(hits) <= 5
    assert all("青枝组" in h["summary"] and "暂未" not in h["summary"] for h in hits)
    assert not memory.recall("青铜组的活动地点？", "now")[0]
    assert memory.trace["subject"] == "group"


def test_two_detours_return_to_parent_across_reopen(memory, registry, tmp_path):
    memory.record("root", "开发记忆检索。", "下一步检查检索入口。", note="job")
    memory.record("child", "先插个问题，研究投影网络。", "接下来核对梯度。", note="job", previous="root")
    memory.record("leaf", "先岔开一下，处理字体。", "标题改为深蓝。", note="job", previous="child")
    memory.record("leaf2", "字重呢？", "使用中黑。", note="job", previous="leaf")
    db = memory_for(tmp_path / "home", tmp_path / "demo", registry=registry)
    hits, previous = db.recall("好了，这个解决了，继续刚才那个。", "job")
    assert hits[0]["id"] == "child" and previous == "leaf2" and hits[0]["context"] == "resume"
    assert db.recall("好了，这个解决了，继续刚才那个。", "job")[0] == hits
    db.record("back", "好了，这个解决了，继续刚才那个。", "继续核对梯度。", note="job", previous=previous)
    hits, previous = memory.recall("回到上一级", "job")
    assert previous == "back" and hits[0]["id"] == "root"
    assert not any(h.get("context") == "resume" for h in memory.recall("回到上一级", "elsewhere")[0])


def test_explicit_parent_beats_similarity_and_never_replays_a_hidden_turn(memory):
    memory.record("parent", "规划桥面。", "先核对承重。", note="a")
    memory.record("kid", "查看材料", "铝板。", parent="parent", note="a", previous="parent")
    assert memory.recall("返回主任务", "a")[0][0]["id"] == "parent"
    memory.record("private", "仅限本地的记录。", "", note="b", privacy=3)
    memory.record("normal", "继续处理方案。", "完成。", parent="private", note="b", previous="private")
    assert all(h["id"] != "private" for h in memory.recall("回到上一级", "b")[0])


def test_known_fact_expiry_conflict_and_recent_suppression(memory):
    for key, city, day in [("first", "北厅", "2026-01-01"), ("second", "南厅", "2026-02-01"),
                           ("third", "西厅", "2026-02-01")]:
        memory.record(key, "议事会场地", f"议事会场地是{city}。", note="work")
        memory.facts.put(key, "议事会场地", city, since=day, confirmed=True)
    assert [h["id"] for h in memory.search("议事会场地？", as_of="2026-01-15")] == ["first"]
    hits, previous = memory.recall("议事会场地？", "work")
    assert {h["id"] for h in hits} == {"second", "third"} and previous == "third"
    assert all(h["context"] == "conflict" and h["evidence"]["span"] == [6, 8] for h in hits)
    assert not memory.search("议事会场地？", as_of="2025-12-01")


def test_explicit_correction_supersedes_only_same_subject_field(memory):
    memory.record("old", "春芽组的活动地点是北厅。", "", note="old")
    memory.record("other", "青石组的活动地点是南厅。", "", note="other")
    memory.record("new", "春芽组的活动地点改到西厅。", "", note="new")
    hits, _ = memory.recall("春芽组的活动地点在哪？", "old")
    assert [h["id"] for h in hits] == ["new"] and "西厅" in hits[0]["summary"]
    assert [h["id"] for h in memory.search("青石组的活动地点在哪？")] == ["other"]


def test_reranker_trains_only_on_valid_feedback_and_undo_restores_all_scores(memory):
    memory.record("a", "请给出海报底色。", "讨论展板颜色。")
    memory.record("pos", "展板底色采用浅蓝。", "海报用蓝色油墨。")
    memory.record("neg", "展板底色采用浅绿。", "海报用绿色油墨。")
    def search():
        return {h["id"]: h for h in memory.search("展板底色")}
    before = search()
    event = memory.feedback("a", "pos", "neg", source="user")
    after = search()
    assert 0 < memory.trace["rerank"]["trained"] <= 2
    assert memory.trace["rerank"]["compared"] == 3
    assert after["pos"]["routes"]["attention"] > 0
    assert after["pos"]["routes"]["learned"] != 0
    assert after["pos"]["score"] - after["neg"]["score"] > before["pos"]["score"] - before["neg"]["score"]
    assert search() == after
    memory.retract(event)
    assert search() == before


def test_whole_layer_matches_independent_forward_and_backward():
    import numpy as np
    from vivian_agent.application.memory_v7.personal import basis
    from vivian_agent.application.memory_v7.projection import gradient, unit
    w = basis(512)
    assert w.shape == (128, 512) and not w.flags.writeable
    rng = np.random.default_rng(60)
    x = np.stack([unit(rng.normal(size=512)) for _ in range(3)])
    y = np.array([[sum(float(a)*float(b) for a, b in zip(vector, row))
                   for row in w] for vector in x])
    assert np.allclose(y, x @ w.T, rtol=1e-11, atol=1e-12)
    def loss(z):
        a, p, n = z / np.linalg.norm(z, axis=1)[:, None]
        return max(0., .25 - a @ (p - n))
    assert loss(y) > 0
    dy = np.zeros_like(y)
    for ij in np.ndindex(y.shape):
        h = np.zeros_like(y)
        h[ij] = 1e-5
        dy[ij] = (loss(y + h) - loss(y - h)) / 2e-5
    g = dy.T @ x
    g /= max(1., np.linalg.norm(g))
    actual = gradient(w, *x)
    np.testing.assert_allclose(actual, g, atol=1e-9, rtol=1e-7)
    assert loss(x @ (w - .15 * actual).T) < loss(y)


def test_normal_workbench_sends_resumed_source_and_instructions(tmp_path, registry, monkeypatch):
    import json
    from uuid import uuid4
    from test_workbench import configure
    from test_commands_runtime import _Completion, _ModelServer
    from vivian_agent.bootstrap.workspace import close_workbench
    from vivian_agent.extensions.agents import review
    from vivian_agent.workbench.api import WorkbenchService

    replies = [_Completion("入口从青石档案开始。"), _Completion("字体用墨绿色。"), _Completion("接着讨论。")]
    with _ModelServer(replies) as stub:
        configure(monkeypatch, tmp_path, stub)
        monkeypatch.setattr(review, "_settings_file", None)
        wb = WorkbenchService(tmp_path / "space", memory_registry=registry)
        try:
            note = wb.create_note(dict(kind="chat", title="层级验证"))["note"]["meta"]["id"]
            keys = []
            for text in ("开发记忆检索。", "先插个问题，改字体。", "回到上一级"):
                key = wb.turns.start(dict(agent="vivian", note_id=note, prompt=text, confirm=True,
                                          idempotency_key=str(uuid4())))["turn_id"]
                keys.append(key)
                for evt in wb.turns.active(key).stream(key):
                    assert evt["type"] != "ApprovalRequested"
                assert wb.turns.snapshot(key)["status"] == "completed"
            sent = stub.captured()[-1]
            body = json.dumps(sent["messages"], ensure_ascii=False)
            assert keys[0] in body and "青石档案" in body and "返回点" in body
            assert "局部" in json.dumps(sent["system"], ensure_ascii=False)
            assert {k for k, version in wb._last_recall[2]} == {keys[0]}
        finally:
            close_workbench(wb)


def test_word_index_keeps_unembedded_sources_and_refreshes_on_late_writes(memory, registry, tmp_path):
    old = memory_for(tmp_path / "home", tmp_path / "demo")
    old.record("old", "海棠设备上次检测为合格。", "", note="old")
    memory.record("new", "荷花装置运行正常。", "")
    assert memory.search("海棠设备检测")[0]["id"] == "old"
    assert memory.trace["lexical"] == "postings"
    old.record("late", "玉兰设备检查需要更新。", "")
    assert memory.search("玉兰设备检查")[0]["id"] == "late"
    assert memory.vector_info("late") is None
    assert memory.search("玉兰设备检查", sparse_only=True)[0]["id"] == "late"


def test_topic_scope_excludes_hypotheticals_and_non_matching_activities(memory):
    memory.record("fact", "青松组的活动地点是北厅。", "")
    memory.record("maybe", "如果青松组的活动地点改到西厅会更好。", "")
    memory.record("mixed", "青松组的活动地点是北厅，白塔组的活动地点是东厅。", "")
    hits, _ = memory.recall("青松组的活动地点？", "fresh")
    assert [h["id"] for h in hits] == ["fact"]
    memory.record("other", "松木组星期三出发。", "")
    assert memory.recall("银杏组的活动时间和地点？", "fresh")[0] == []


def test_persistent_branch_is_stable_under_unrelated_append(memory):
    memory.record("z", "纸船模型的折叠说明。", "好的。")
    memory.record("x", "纸船模型怎么折叠？", "先把纸张对折。")
    def support():
        return {h["id"]: h["routes"]["forest"] for h in memory.search("纸船模型的折叠说明")
                if h["id"] in ("z", "x")}
    first = support()
    memory.record("000", "车站发车时间改到了七点。", "收到。")
    assert first and first == support()


def test_story_evidence_can_cover_an_unnamed_person_without_inventing_a_date(memory):
    for key, text in [("place", "地点是青岚港。"), ("person", "人物是一位领航员。"), ("weather", "天气是大雾。")]:
        assert memory.record(key, text, "收到。", note=key)
    prompt = "请根据之前记忆中的时间、地点和人物写个短故事。"
    hits, _ = memory.recall(prompt, "fresh")
    assert {"place", "person"} <= {h["id"] for h in hits}
    assert memory.trace["aspects"]["supported"] == ["place", "person"]
    memory.record("time", "时间是星期日清晨六点。", "", note="elsewhere")
    hits, _ = memory.recall(prompt, "fresh")
    assert {"time", "place", "person"} <= {h["id"] for h in hits}
    assert memory.trace["aspects"]["supported"] == ["time", "place", "person"]


def test_inventory_recall_chooses_the_decision_over_the_request_to_save(memory):
    text = ("我在做一个小项目，名字叫「木格库存板」。同一批材料在不同摊位轮流使用，表格经常对不上。"
            "准备测试整箱和半箱归还。今天讨论了退货细节，最终约定如下。归还时以现场清点数回补库存。"
            "请帮我保留这份关于木格库存板的阶段记录。下次碰头把各自的试用记录带来。")
    memory.record("board", text, "我记下了试用安排。", note="source")
    query = "木格库存板拿什么数字恢复库存？"
    for hits in (memory.search(query), memory.recall(query, "empty")[0]):
        assert hits[0]["id"] == "board"
        assert "现场清点数" in hits[0]["summary"]
        evidence = hits[0]["evidence"]
        assert evidence["message_id"] == "board/0"
        assert "现场清点数" in text[slice(*evidence["span"])]



def test_unrelated_question_keeps_thread_link_without_promoting_it(memory):
    memory.record("date", "星海读书会定在下周三下午。", "收到。", note="archive")
    memory.record("paint", "城门的速写用什么笔？", "试试蓝色铅笔。", note="live")
    hits, previous = memory.recall("星海读书会定在什么时候？", "live")
    assert previous == "paint"
    assert hits[0]["id"] == "date" and "下周三" in hits[0]["summary"]


def test_requested_advice_is_cited_from_the_reply_even_after_a_statement(memory):
    prompt = "手工纸灯笼的提手太滑，想给它加一层防滑材料。"
    reply = "在握把上绕几圈麻绳。"
    memory.record("craft", prompt, reply, note="crafts")
    hit = memory.recall("手工纸灯笼的提手你上次建议加什么防滑材料？", "new")[0][0]
    assert hit["evidence"]["message_id"] == "craft/1"
    assert "麻绳" in hit["summary"] and "麻绳" in reply[slice(*hit["evidence"]["span"])]


def test_standalone_heading_does_not_replace_the_decision(memory):
    text = ("项目名字叫「灯塔手册」。备选方案打算用圆点区分不同的水深，已经作废。"
            "灯塔手册该如何区分不同的水深，小组确认的结论如下。采用由浅到深的蓝色条带。")
    memory.record("atlas", text, "收到。", note="atlas")
    hit = memory.recall("灯塔手册该如何区分不同的水深？", "new")[0][0]
    assert "蓝色条带" in hit["summary"] and "蓝色条带" in text[slice(*hit["evidence"]["span"])]
