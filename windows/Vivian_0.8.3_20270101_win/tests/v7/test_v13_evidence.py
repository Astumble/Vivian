import pytest
from contracts.v1 import Feedback, Retract
from vivian_agent.application.memory import Memory


def signal(key, origin="user", target="a", sign=1, observed=0):
    return Feedback(version="1", kind="feedback", project_id="alpha", event_id=key,
                    anchor="q", target=target, origin=origin, sign=sign,
                    observed_version=observed, confidence=.8)


def setup_db(tmp_path):
    m = Memory(tmp_path / "db", "alpha")
    for key in ("a", "b"):
        m.record(key, "说明", "材料")
    m.record("q", "请求", "完成", presented=m.search("说明"))
    return m


def test_user_priority_across_reopen_and_retraction(tmp_path):
    m = setup_db(tmp_path)
    model = signal("m", "model", sign=-1)
    assert m.evidence.add(model)
    assert not m.evidence.add(model)
    assert m.evidence.replay("q") == {"a": -.8}
    m.evidence.add(signal("u"))
    m.evidence.add(signal("t", "test", sign=-1))
    assert m.evidence.replay("q") == {"a": .8}
    reopened = Memory(m.path, "alpha")
    expected = reopened.evidence.replay("q", exclude={"u"})
    event = Retract(version="1", kind="retract", project_id="alpha", event_id="r", retracts="u")
    assert reopened.evidence.add(event)
    assert not reopened.evidence.add(event)
    assert reopened.evidence.replay("q") == expected == {"a": -.8}
    with pytest.raises(ValueError, match="CONFLICT"):
        m.evidence.add(signal("m", "user"))


def test_reject_stale_missing_unattributed_or_foreign(tmp_path):
    m = setup_db(tmp_path)
    m.record("unused", "其他", "无")
    with pytest.raises(KeyError):
        m.evidence.add(signal("bad", target="missing"))
    with pytest.raises(ValueError, match="STALE"):
        m.evidence.add(signal("bad", observed=9))
    for origin in ("model", "test"):
        with pytest.raises(ValueError, match="ATTRIBUTION"):
            m.evidence.add(signal("bad", origin, target="unused"))
    with pytest.raises(PermissionError):
        Memory(m.path, "beta", shared=["alpha"]).evidence.add(signal("bad"))
    assert m.evidence.replay("q") == {}


def test_legacy_adapters_write_reversible_signed_evidence(tmp_path):
    m = setup_db(tmp_path)
    m.learn("q", dict(summary="结果", concepts=[], importance=.6, links=[dict(id="a", score=-.6)]))
    assert m.evidence.replay("q") == {"a": -.6}
    pair = m.feedback("q", "a", "b", source="user")
    assert m.evidence.replay("q") == {"a": 1., "b": -1.}
    m.retract(pair)
    assert m.evidence.replay("q") == {"a": -.6}
    m.undo("q")
    assert m.evidence.replay("q") == {}
