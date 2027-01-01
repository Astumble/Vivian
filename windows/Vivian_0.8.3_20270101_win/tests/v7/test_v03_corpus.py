"""V03 checks use synthetic fixtures only. Never run a holdout query here."""
from collections import Counter
import json
from pathlib import Path

import pytest
from vivian_agent.application.memory import Memory, features

from qa.retrieval.corpus import load_gold, load_inputs

ROOT = Path(__file__).resolve().parents[2]


def test_legacy_preserves_original_order_and_six_misses():
    notes, questions = load_inputs("legacy")
    gold = load_gold("legacy")
    original = json.loads((ROOT / "qa/retrieval/memory_cases.json").read_text(encoding="utf-8-sig"))
    assert len(notes) == len(questions) == len(gold) == 16
    assert [(n.id, n.prompt, n.answer) for n in notes] == [
        (str(i), text, "") for i, (_, text) in enumerate(original["notes"])
    ]
    assert [(q.query, gold[q.id].source_id) for q in questions] == [
        (text, str(i)) for text, i in original["cases"]
    ]
    for owner, name in [("V01", "benchmark"), ("V05", "benchmark"), ("V03", "legacy-run")]:
        run = json.loads((ROOT / f"reports/v7/{owner}/{name}.json").read_text(encoding="utf-8-sig"))
        assert set(run["metrics"]) == {"sparse", "personal-v1", "personal-lite"}
        for scores in run["metrics"].values():
            misses = [q for q, rank in zip(questions, scores["ranks"], strict=True)
                      if rank is None or rank > 3]
            assert [q.id for q in misses] == ["L09", "L11", "L12", "L13", "L14", "L15"]
            assert [q.query for q in misses] == scores["missed_at_3"]
            assert scores["hit1"] == scores["hit3"] == 10


@pytest.mark.parametrize("split", ["dev", "holdout"])
def test_group_coverage_and_source_traceability(split):
    notes, questions = load_inputs(split)
    gold = load_gold(split)
    index = {n.id: n for n in notes}
    assert len(index) == len(notes)
    assert len(questions) == 20 and set(gold) == {q.id for q in questions}
    assert Counter(g.group for g in gold.values()) == dict(
        no_overlap=4, multi_topic=4, cross_project=4, no_answer=4, error_code=4)
    for q in questions:
        assert q.request() == {"query": q.query}
        g = gold[q.id]
        assert g.reason.strip()
        if g.group == "no_answer":
            assert g.source_id is None and g.evidence is None
            continue
        n = index[g.source_id]
        assert q.project == n.project and n.date < q.date
        assert g.evidence and g.evidence in n.answer
        if g.group == "no_overlap":
            assert features(q.query).keys().isdisjoint(features(n.prompt + " " + n.answer))
        if g.group == "cross_project":
            assert any(other.project != n.project and other.prompt == n.prompt
                       and other.answer != n.answer for other in notes)
