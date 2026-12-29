"""M02. Check what a fresh note actually receives, using only synthetic turns."""
import json
from pathlib import Path

import pytest

from contracts.v1 import Evidence, Scope
from vivian_agent.application import memory
from vivian_agent.application.memory_v7 import semantic
from vivian_agent.application.memory_v7.integration import retrieve


ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def model():
    for module in (memory, semantic):
        assert Path(module.__file__).resolve().is_relative_to(ROOT / "app" / "src")
    return semantic.LocalBGE(ROOT / "models" / "bge-small-zh-v1.5")


def open_memory(tmp_path, model, project="demo", *, ceiling=2, shared=()):
    scope = Scope(version="1", project_id=project, readable=(project, *shared), writable=(project,),
                  privacy=ceiling, policy_version="m02", purpose="recall")
    return semantic.semantic_registry(model).open(tmp_path / "turns.sqlite", scope)


def test_old_question_matches_but_answer_reaches_new_note(tmp_path, model):
    db = open_memory(tmp_path, model)
    answer = "这本手册的封面图片约定统一使用无损的 PNG 格式。"
    db.record("cover", "封面图片用哪种文件格式？", answer, note="old")
    db = open_memory(tmp_path, model)
    hits, previous, trace = retrieve(db, "封面图片用什么文件格式？", "new")
    assert previous is None and trace["engine"] == "local-bge" and trace["fallback"] is None
    hit, = hits
    assert hit["id"] == "cover"
    assert hit["summary"] == answer.rstrip("。")
    ref = Evidence.model_validate_json(json.dumps(hit["evidence"]))
    assert ref.message_id == "cover/1" and db.segments.text(ref) == answer


@pytest.mark.parametrize("reply", ["好的，我记下了。", "收到！", "明白了。", "OK."])
def test_keyword_fallback_keeps_user_fact_instead_of_receipt(tmp_path, model, reply):
    db = open_memory(tmp_path, model)
    fact = "样张打样时我选的是哑光纸。"
    db.record("paper", fact, reply, note="old")
    offline = open_memory(tmp_path, semantic.LocalBGE(tmp_path / "absent"))
    hits, previous, trace = retrieve(offline, "样张打样选了什么纸？", "new")
    assert previous is None and trace == {"engine": "sparse", "fallback": "FileNotFoundError"}
    hit, = hits
    assert hit["summary"] == fact.rstrip("。")
    ref = Evidence.model_validate_json(json.dumps(hit["evidence"]))
    assert ref.message_id == "paper/0" and offline.segments.text(ref) == fact


@pytest.mark.parametrize("hybrid", [True, False])
@pytest.mark.parametrize("question, receipt", [
    ("样张用什么纸？", "好的，我记下了。"),
    ("样张用什么纸", "收到。"),
    ("收到", "明白了。"),
    ("样张用什么纸？", ""),
])
def test_no_evidence_in_question_or_receipts(tmp_path, model, hybrid, question, receipt):
    db = open_memory(tmp_path, model) if hybrid else memory.Memory(tmp_path / "sparse.db", "demo")
    db.record("empty", question, receipt, note="old")
    assert db.search(question)[0]["id"] == "empty"
    assert db.recall(question, "new") == ([], None)
    assert db.source("empty")["messages"][0]["text"] == question


def test_dev_topic_and_question_matches_keep_source_but_cite_reply(tmp_path, model):
    from qa.retrieval.corpus import load_gold, load_inputs

    records, queries = load_inputs("dev")
    gold = load_gold("dev")
    stores = {project: open_memory(tmp_path, model, project) for project in ("fjord", "pine")}
    for s in records:
        stores[s.project].record(s.id, s.prompt, s.answer, note=s.id)
    for q in queries:
        if q.id not in {"D01", "D02", "D07", "D11", "D14", "D16"}:
            continue
        db = stores[q.project]
        hits, previous, trace = retrieve(db, q.query, "new")
        assert previous is None and not trace["fallback"]
        hit = hits[0]
        assert hit["id"] == gold[q.id].source_id
        assert gold[q.id].evidence in hit["summary"], q.id
        ref = Evidence.model_validate_json(json.dumps(hit["evidence"]))
        assert ref.message_id == hit["id"] + "/1" and ref.project_id == q.project
        assert hit["summary"] in db.segments.text(ref)


@pytest.mark.parametrize("hybrid", [True, False])
def test_keep_one_local_sentence_even_when_question_is_an_exact_match(tmp_path, model, hybrid):
    db = open_memory(tmp_path, model) if hybrid else memory.Memory(tmp_path / "sparse.db", "demo")
    prompt = "样张的边距是多少？"
    prefix, reply = "收到。", "样张的边距是七毫米。"
    db.record("layout", prompt, prefix + reply + "样张另有无关备注。", note="old")
    hits, _ = db.recall(prompt, "new")
    hit, = hits
    assert hit["summary"] == reply.rstrip("。")
    ref = Evidence.model_validate_json(json.dumps(hit["evidence"]))
    assert ref.message_id == "layout/1"
    assert ref.span == (len(prefix), len(prefix + reply))
    assert db.segments.text(ref) == reply


@pytest.mark.parametrize("hybrid", [True, False])
def test_selected_reply_respects_project_revocation_level_and_redaction(tmp_path, model, hybrid):
    provider = model if hybrid else semantic.LocalBGE(tmp_path / "missing")
    owner = open_memory(tmp_path, provider, "owner")
    query = "校对版交付给谁？"
    owner.record("proof", query, "校对版交付给纸翼组 print@example.invalid。", note="old")
    owner.record("restricted", query, "仅限本地 蓝页组。", note="old")
    if hybrid:
        result = next(hit for hit in owner.search(query) if hit["id"] == "proof")
        assert "[已脱敏]" in result["summary"] and "print" not in result["summary"]
    reader = open_memory(tmp_path, provider, "reader", shared=("owner",))
    for db in (owner, reader):
        hits, previous = db.recall(query, "new")
        hit, = hits
        assert previous is None and hit["id"] == "proof"
        assert "纸翼组" in hit["summary"] and "[已脱敏]" in hit["summary"]
        assert "print" not in str(hits) and "example" not in str(hits)
        ref = Evidence.model_validate_json(json.dumps(hit["evidence"]))
        assert ref.level == 2 and ref.project_id == "owner" and ref.message_id == "proof/1"
        assert db.segments.text(ref) == "校对版交付给纸翼组 print@example.invalid。"
    assert open_memory(tmp_path, provider, "reader").recall(query, "new") == ([], None)
    assert open_memory(tmp_path, provider, "owner", ceiling=1).recall(query, "new") == ([], None)


@pytest.mark.parametrize("hybrid", [True, False])
@pytest.mark.parametrize("prompt, reply, query, expected", [
    ("我更喜欢先演示如何装订样张。", "好的，我记下了。", "装订样张的演示偏好？", "我更喜欢先演示如何装订样张"),
    ("我把样张尺寸定为横版。", "是否需要打印？", "样张尺寸怎么定？", "我把样张尺寸定为横版"),
    ("样张用纸是棉纸", "好的，已经记下了。", "样张用纸？", "样张用纸是棉纸"),
    ("样张的边距是多少？", "样张的边距是多少？样张边距是七毫米。", "样张的边距是多少？", "样张边距是七毫米"),
    ("样张的边距是多少？", "样张边距是七毫米。样张边距还要改吗？", "样张的边距是多少？", "样张边距是七毫米"),
    ("样张用纸？", "收到。哑光纸。", "样张用纸？", "哑光纸"),
    ("样张选了哑光纸。", "好的，样张选了哑光纸。", "样张选了什么？", "哑光纸"),
])
def test_only_cite_a_statement_once(tmp_path, model, hybrid, prompt, reply, query, expected):
    db = open_memory(tmp_path, model) if hybrid else memory.Memory(tmp_path / "sparse.db", "demo")
    db.record("paper", prompt, reply, note="old")
    hits, _ = db.recall(query, "new")
    hit, = hits
    assert hit["summary"].count(expected) == 1
    ref = Evidence.model_validate_json(json.dumps(hit["evidence"]))
    assert expected in db.segments.text(ref) and "？" not in db.segments.text(ref)


@pytest.mark.parametrize("hybrid", [True, False])
@pytest.mark.parametrize("level, cap", [(1, 400), (2, 160)])
def test_long_question_does_not_hide_bounded_reply(tmp_path, model, hybrid, level, cap):
    db = open_memory(tmp_path, model) if hybrid else memory.Memory(tmp_path / "sparse.db", "demo")
    query = "样张页脚的暗记是什么？"
    answer = "月牙图标" + "留白" * 210 + "不应超长"
    db.record("mark", "背景说明。" * 90 + query, answer, note="old", privacy=level)
    hits, _ = db.recall(query, "new")
    hit, = hits
    assert hit["summary"].startswith("月牙图标") and len(hit["summary"]) <= cap
    ref = Evidence.model_validate_json(json.dumps(hit["evidence"]))
    assert ref.message_id == "mark/1" and ref.level == level
    assert db.segments.text(ref) == hit["summary"]
