"""Run only synthetic development queries, never the held-out split."""
from vivian_agent.application.memory import Memory
from qa.retrieval.corpus import load_inputs


def test_frozen_dev_requests_stay_in_their_memory_scope(tmp_path):
    from qa.retrieval.audit import verify

    verify()
    notes, questions = load_inputs("dev")
    db = tmp_path / "development.sqlite"
    memories = {n.project: Memory(db, n.project, engine="sparse") for n in notes}
    for n in notes:
        assert memories[n.project].record(n.id, n.prompt, n.answer)

    hits = {q.id: memories[q.project].search(**q.request()) for q in questions}
    for q in questions:
        assert all(h["project"] == q.project for h in hits[q.id])
    # The same prompt has two conflicting records across projects.
    assert "s64" in {h["id"] for h in hits["D02"]}
    assert "s52" not in {h["id"] for h in hits["D02"]}
    assert "s52" in {h["id"] for h in memories["pine"].search("邮差队列")}
