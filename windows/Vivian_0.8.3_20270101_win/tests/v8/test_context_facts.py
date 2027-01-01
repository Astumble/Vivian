"""Cross-chat factual recall, real desktop encoder, disposable projects only."""
from pathlib import Path
import pytest
from vivian_agent.application.memory_v7.semantic import LocalBGE, semantic_registry
from vivian_agent.extensions.agents.vivian import memory_for

@pytest.fixture(scope="module")
def registry():
    return semantic_registry(LocalBGE(Path(__file__).resolve().parents[2]/"models/bge-small-zh-v1.5"))

@pytest.fixture
def m(tmp_path,registry):
    return memory_for(tmp_path/"data",tmp_path/"one",registry=registry)

Q="你觉得今天的天气怎么样？"

def test_two_answers_from_one_turn(m):
    m.record("meeting","松塔组的会议地点是北厅。松塔组的会议时间是九点。我的鞋是橙色。","好的。",note="a")
    hits,_=m.recall("松塔组的会议地点和时间是什么？","b")
    assert len(hits)==1
    h=hits[0]
    assert "九点" in h["summary"] and "北厅" in h["summary"] and "鞋" not in h["summary"]
    assert len(h["citations"])==2 and h["evidence"]==h["citations"][0]
    assert all(ref["source_version"]==0 for ref in h["citations"])

@pytest.mark.parametrize("prefix",["","今天的天气很适合散步。"])
def test_city_hint_not_live_weather(m,prefix):
    m.record("city",prefix+"我住在青禾市。","好的。",note="a")
    hits,_=m.recall(Q,"b")
    assert len(hits)==1 and "青禾市" in hits[0]["summary"]
    assert hits[0]["context"]=="historical_city" and "散步" not in hits[0]["summary"]

def test_old_denial_is_not_evidence_even_if_recent(m):
    m.record("old",Q,"我无法确定当地实时天气。",note="a")
    for note in ("b","a"):
        assert not m.recall(Q,note)[0]

def test_other_project_local_only_and_city_override(m,tmp_path,registry):
    m.record("local","我住在橙叶市。","好的。",note="a",privacy=3)
    m.record("city","我住在青禾市。","好的。",note="a")
    m.record("new","我现在住在蓝溪市。","收到。",note="c")
    hits,_=m.recall(Q,"d")
    assert [h["id"] for h in hits]==["new"]
    assert not m.recall("北京今天的天气怎么样？","d")[0]
    assert not memory_for(tmp_path/"data",tmp_path/"two",registry=registry).recall(Q,"d")[0]

def test_no_assistant_guess_or_conditional_location(m):
    m.record("guess","如果我住在枫叶市。","我住在蓝溪市。",note="a")
    assert not m.recall(Q,"b")[0]

def test_forest_routes_real_queries(m):
    for i,p in enumerate(["松塔开会地点是北厅。","下午会议在北厅。","纸舟的外壳是靛蓝色。","我喜欢吃苹果。"]):
        m.record(str(i),p,"好的。",note="a")
    hits,_=m.recall("松塔开会地点在哪？","b")
    stats=m.trace["forest"]
    assert hits[0]["id"]=="0" and stats["roots"]>=2 and stats["routed"]>0
    assert hits[0]["routes"]["forest"]>0 and stats["global"] is False
    assert stats["candidates"]>=len(hits)

def test_no_unused_personal_details(m):
    m.record("s","松塔组会议地点是东厅。松塔组的会议时间是三点。松塔组会议经费是五百。","收到。",note="a")
    h=m.recall("松塔组的会议地点和时间是什么？","b")[0][0]
    assert "东厅" in h["summary"] and "三点" in h["summary"] and "五百" not in h["summary"]

def test_branch_backstop_and_overlapping_membership(m):
    import numpy as np
    docs={"a":np.array([1.,0.,0.]),"b":np.array([0.,1.,0.]),"c":np.array([.707,.707,0.])}
    scores,stats=m.forest.route_live(docs,docs["a"],{})
    assert not stats["global"] and scores["a"]>scores["c"]>0 and "b" not in scores
    scores,stats=m.forest.route_live(docs,np.array([0.,0.,1.]),{})
    assert stats["global"] and not scores

def test_forest_unavailable_still_returns_real_bge(m,monkeypatch):
    m.record("p","纸舟的外壳是靛蓝色。","好的。",note="first")
    def unavailable(*args):
        raise RuntimeError("synthetic branch failure")
    monkeypatch.setattr(type(m.forest),"route_live",unavailable)
    hits,_=m.recall("纸舟的外壳是什么颜色？","other")
    assert hits[0]["id"]=="p" and m.trace["engine"]=="local-bge"
    assert m.trace["forest"]["global"] and m.trace["forest"]["error"]=="RuntimeError"

def test_do_not_mix_subjects(m):
    m.record("mixed","松塔组会议地点是北厅。白帆组会议时间是八点。松塔组会议时间是九点。","好的。",note="a")
    hit=m.recall("松塔组会议地点和时间是什么？","b")[0][0]
    assert "九点" in hit["summary"] and "八点" not in hit["summary"]

def test_exclude_conditional_and_obsolete_city(m):
    m.record("first","我住在青禾市。","好的。",note="a")
    m.record("later","我已经搬走了。","好的。",note="b")
    assert not m.recall(Q,"c")[0]

def test_keep_explicit_project_and_time_limits(m):
    m.record("past","我住在青禾市。","好的。",note="a")
    m.record("outside","我住在火树市。","好的。",note="b",privacy=3)
    assert [h["id"] for h in m.recall("今天本地天气怎么样？","d")[0]]==["past"]
    assert not m.recall("如果我去上海，今天的天气怎么样？","d")[0]

def test_multiple_fields_of_assistant_reply(m):
    m.record("reply","松塔组会议安排好了么？","松塔组会议地点是北厅。松塔组会议时间是九点。",note="a")
    hit=m.recall("松塔组会议时间和地点是什么？","b")[0][0]
    assert "九点" in hit["summary"] and "北厅" in hit["summary"]
    assert all(r["message_id"].endswith("/1") for r in hit["citations"])

def test_location_hint_only_shows_coarse_user_fact(m):
    m.record("street","我住在青禾市。我的地址是青禾路123号。","好的。",note="a",privacy=2)
    hits=m.recall(Q,"b")[0]
    assert hits[0]["summary"]=="我住在青禾市" and "123" not in str(hits)
