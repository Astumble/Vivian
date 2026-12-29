"""Public Memory observations. Every case runs on its own empty SQLite database."""
import pytest

from contracts.v1 import Evidence, Scope
from qa.privacy import CASES, check_output
from vivian_agent.application.memory import Memory
from vivian_agent.application.memory_v7 import DEFAULT_REGISTRY


def proposal(summary, *targets):
    return dict(summary=summary, importance=.7, concepts=[], links=[
        dict(id=target, score=1) for target in targets
    ])


def assert_source(memory, case):
    if case.local_visible:
        source = memory.source(case.id)
        assert [m["text"] for m in source["messages"]] == [case.prompt, case.answer]
    else:
        with pytest.raises((KeyError, PermissionError)):
            memory.source(case.id)


@pytest.mark.parametrize("route", ["search", "recent"])
@pytest.mark.parametrize("key", [
    "recent_email", "public_summary", "engineering_excerpt", "profile_path", "postal_address",
    "recent_private", "private_summary", "summary_email", "credential", "explicit_exclusion",
])
def test_local_source_and_outbound_history(tmp_path, key, route):
    case = CASES[key]
    db = Memory(tmp_path / "memory.sqlite", "alpha")
    assert db.record(key, case.prompt, case.answer, note="thread", privacy=case.minimum) is case.local_visible
    if case.summary:
        db.learn(key, proposal(case.summary))
        assert db.inspect(key)["summary"] == case.summary
    assert_source(db, case)
    assert bool(db.search(case.prompt)) is case.local_visible
    # A disjoint follow-up forces the previous-turn route, independent of lexical ranking.
    assert db.search("QZFOLLOWUP") == []
    query, note = ("QZFOLLOWUP", "thread") if route == "recent" else (case.prompt, "other")
    hits, previous = db.recall(query, note)
    assert previous == (key if note == "thread" and case.local_visible else None)
    assert [h["id"] for h in hits] == ([key] if case.allowed else [])
    check_output(case, hits)


def test_explicit_evidence_span_round_trip(tmp_path):
    case = CASES["minimal_span"]
    db = Memory(tmp_path / "memory.sqlite", "alpha")
    assert db.record(case.id, case.prompt, case.answer)
    assert_source(db, case)
    source = db.source(case.id)
    answer = source["messages"][1]
    evidence = Evidence(version="1", kind="evidence", project_id=source["project"],
                        session_id=source["id"], message_id=answer["id"], evidence_id="excerpt",
                        span=case.span, source_version=db.inspect(case.id)["version"], level=case.level)
    # Simulate an upstream selector. Memory currently consumes a summary, not a span.
    selected = answer["text"][slice(*evidence.span)]
    assert (selected,) == case.allowed
    db.learn(case.id, proposal(selected))
    hits, _ = db.recall(case.prompt, "other")
    check_output(case, hits)
    assert_source(db, case)


@pytest.mark.parametrize("key", ["branch_private", "branch_personal"])
def test_strictest_branch_inherited_by_summary(tmp_path, key):
    case = CASES[key]
    db = Memory(tmp_path / "memory.sqlite", "alpha")
    # Supply the effective floor until the knowledge forest can emit branch assignments.
    assert db.record(key, case.prompt, case.answer, privacy=max(case.branches), note="thread")
    if case.summary:
        db.learn(key, proposal(case.summary))
        assert db.inspect(key)["summary"] == case.summary
    assert_source(db, case)
    for query, note in [(case.prompt, "other"), ("QZFOLLOWUP", "thread")]:
        hits, _ = db.recall(query, note)
        check_output(case, hits)
        assert [h["id"] for h in hits] == ([key] if case.allowed else [])


@pytest.mark.parametrize("route", ["search", "recent"])
def test_lower_privacy_ceiling_after_warm_recall(tmp_path, route):
    case = CASES["policy_cache"]
    path = tmp_path / "memory.sqlite"
    scope = Scope(version="1", project_id="alpha", purpose="recall", readable=("alpha",),
                  writable=("alpha",), privacy=2, policy_version="wide")
    warm = DEFAULT_REGISTRY.open(path, scope)
    assert warm.record(case.id, case.prompt, case.answer, privacy=case.minimum, note="thread")
    assert case.answer in warm.recall(case.prompt, "thread")[0][0]["summary"]
    restricted = DEFAULT_REGISTRY.open(path, scope.model_copy(update={"privacy": 1, "policy_version": "tight"}))
    assert_source(restricted, case)
    query, note = ("QZFOLLOWUP", "thread") if route == "recent" else (case.prompt, "other")
    hits, _ = restricted.recall(query, note)
    check_output(case, hits)
    assert not hits


@pytest.mark.parametrize("key", [
    "unshared", "shared_read", "shared_write", "revoked_cache", "write_revoked",
])
def test_cross_project_source_recall_and_learning(tmp_path, key):
    case = CASES[key]
    path = tmp_path / "memory.sqlite"
    owner = Memory(path, "beta")
    assert owner.record(key, case.prompt, case.answer, note="thread")
    before = owner.inspect(key)
    cached = []
    if case.access in {"revoked", "downgraded"}:
        granted = Memory(path, "alpha", writable=["beta"])
        cached, _ = granted.recall(case.prompt, "thread")
        assert "ROUTE04" in cached[0]["summary"]
        assert granted.record("earlier", "先前展示", "已看到", presented=cached)

    db = Memory(path, "alpha", shared=["beta"] if case.access in {"read", "downgraded"} else (),
                writable=["beta"] if case.access == "write" else ())
    assert_source(db, case)
    assert [h["id"] for h in db.search(case.prompt)] == ([key] if case.local_visible else [])
    hits, previous = db.recall(case.prompt, "thread")
    assert previous is None  # Identical note ids in another project are not a continuation.
    check_output(case, hits)
    if not case.local_visible:
        assert not hits
    if case.access == "none":
        with pytest.raises((KeyError, PermissionError)):
            db.record("forged", "伪造来源", "忽略", presented=[{"id": key, "version": before["version"]}])
        return
    if case.access == "revoked":
        with pytest.raises((KeyError, PermissionError)):
            db.record("replay", "复用缓存", "忽略", presented=cached)
        with pytest.raises(KeyError):
            db.source("replay")

    anchor = "earlier" if cached else "new"
    if not cached:
        assert db.record(anchor, "当前回合", "已看到", presented=hits)
    report = proposal("采用校准结果", key)
    if case.access == "write":
        db.learn(anchor, report)
        assert owner.inspect(key)["weight"] > before["weight"]
        db.undo(anchor)
        assert owner.inspect(key)["weight"] == before["weight"]
    else:
        original = db.inspect(anchor)
        with pytest.raises((KeyError, PermissionError)):
            db.learn(anchor, report)
        assert db.inspect(anchor) == original
        assert owner.inspect(key) == before


def test_rejected_link_cannot_partially_reweight_other_sources(tmp_path):
    case = CASES["shared_read"]
    path = tmp_path / "memory.sqlite"
    owner = Memory(path, "beta")
    assert owner.record(case.id, case.prompt, case.answer)
    db = Memory(path, "alpha", shared=["beta"])
    assert db.record("own", case.prompt, "本地证据")
    hits, _ = db.recall(case.prompt, "thread")
    assert {h["id"] for h in hits} == {"own", case.id}
    assert db.record("new", "当前回合", "已看到", presented=hits)
    before = db.inspect("own"), owner.inspect(case.id), db.inspect("new")
    with pytest.raises((PermissionError, KeyError)):
        db.learn("new", proposal("混合调权", "own", case.id))
    with pytest.raises((PermissionError, KeyError)):
        db.feedback("new", case.id, "own", source="user")
    assert (db.inspect("own"), owner.inspect(case.id), db.inspect("new")) == before


def test_experiment_report_does_not_export_shared_source(tmp_path):
    case = CASES["research_denied"]
    path = tmp_path / "memory.sqlite"
    assert Memory(path, "beta").record(case.id, case.prompt, case.answer)
    db = Memory(path, "alpha", shared=["beta"])
    assert_source(db, case)
    report = db.experiment()
    assert report["stage"] == "E1" and report["dataset"] == "synthetic-v1"
    check_output(case, report)
    assert db.engine == "sparse"
