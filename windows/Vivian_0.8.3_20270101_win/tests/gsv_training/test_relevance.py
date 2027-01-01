"""Speculative speech can abstain. A rank is never permission to speak."""

import pytest
from native_app.interaction.predict import Predictor, EXAMPLES

from qa.gsv_training.relevance import OFF_TOPIC, check
from .test_inflight import prepare


def test_unrelated_dialogue_does_not_submit_a_synthesis_job(tmp_path):
    speech, models, ticket, sync = prepare(tmp_path)
    try:
        speech.net = Predictor(tmp_path / "weights")
        speech.train()
        evidence = check(speech, ticket)
        assert evidence["queued"] == 0 and not evidence["submitted"]
        assert models.calls == 0 and not sync.is_set() and not speech.library.rows
    finally:
        speech.close()


@pytest.mark.parametrize("trained", [False, True])
def test_negative_or_out_of_scope_prompts_are_not_queued(tmp_path, trained):
    p = Predictor(tmp_path)
    if trained:
        p.fit()
    misses = [(q, p.rank(q)) for q in OFF_TOPIC if p.rank(q)]
    assert not misses
    assert p.rank("你好")[0]["text"] == "你好。"
    assert p.rank("谢谢你")[0]["text"] == "不客气。"


def test_held_out_repeated_intents_still_get_ranked(tmp_path):
    Predictor(tmp_path).fit()
    p = Predictor(tmp_path)
    for answer, _, held in EXAMPLES:
        for query in held.split("|"):
            assert p.rank(query, 1)[0]["text"] == answer
    assert p.rank("请你帮我看一下")[0]["text"] == "好的，我先检查一下。"
    assert p.rank("我没听清楚")[0]["text"] == "可以再说一遍吗？"
    assert all("暂停" not in c["text"] for c in p.rank("查一下"))


def test_no_percentage_claim_when_every_held_out_prompt_is_used(tmp_path):
    rows = [
        dict(query=q, answer=a, positive=True) for a, _, held in EXAMPLES for q in held.split("|")
    ]
    p = Predictor(tmp_path)
    summary = p.fit(rows)
    assert summary["heldout"] == 0 and summary["accuracy"] is None and summary["baseline"] is None
    assert p.rank("你好呀")[0]["text"] == "你好。"


def test_local_feedback_overrides_without_contaminating_evaluation(tmp_path):
    rows = [
        dict(query="你好", answer="你好。", positive=False),
        dict(query="明天见啦", answer="路上小心。", positive=True),
        dict(query="报一下同步结果", answer="请看检查记录。", positive=True),
    ]
    brief = Predictor(tmp_path).fit(rows)
    assert brief["heldout"] == 15
    loaded = Predictor(tmp_path)
    assert loaded.rank("你好！") == []
    assert loaded.rank("明天见啦")[0]["text"] == "路上小心。"
    assert loaded.rank("报一下同步结果")[0]["text"] == "请看检查记录。"
    loaded.fit(rows + [dict(query="你好", answer="你好。", positive=True)])
    assert Predictor(tmp_path).rank("你好")[0]["text"] == "你好。"


def test_speculation_respects_available_memory_and_system_pressure(tmp_path):
    from native_app.interaction.load import ForecastBudget

    budget = ForecastBudget()
    assert budget.evaluate(4, 7000, 0.15, loaded=False) == 4
    assert budget.evaluate(4, 2200, 0.15, loaded=False) == 1
    assert budget.evaluate(4, 7000, 0.95, loaded=True) == 1
    assert budget.evaluate(4, 1100, 0.15, loaded=False) == 0
    assert budget.evaluate(4, 1100, 0.15, loaded=True) == 1
    assert budget.evaluate(4, 500, 0.20, loaded=True) == 0
    assert budget.evaluate(0, 8000, 0.10, loaded=True) == 0

    speech, models, ticket, sync = prepare(tmp_path)
    try:
        speech.budget.sample = lambda: (450, None)
        speech.forecast(ticket, "你好", 1)
        assert speech.status()["headroom"]["limit"] == 0
        assert not models.calls and not sync.is_set() and speech.speculation is None
        speech.budget.sample = lambda: (7200, 0.39)
        speech.forecast(ticket, "你好", 1)
        assert models.started.wait(2)
        assert speech.status()["headroom"]["limit"] == 4
        assert not sync.is_set()
    finally:
        speech.close()
