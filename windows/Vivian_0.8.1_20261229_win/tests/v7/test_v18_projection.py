import numpy as np
import pytest
from contracts.v1 import Feedback, Retract
from contracts.v1 import Scope
from vivian_agent.application.memory import Memory
from vivian_agent.application.memory_v7.encoder import LocalEncoder


def fixture_encoder(m, coords):
    scope = Scope(version="1", project_id=m.project, readable=(m.project,), writable=(m.project,),
                  purpose="learn", policy_version="fixture", privacy=2)

    def embed(text):
        return next((v for k, v in coords.items() if k in text), (0, 0, 1))

    return LocalEncoder(scope, "fixed", "v1", 3, embed, embed)


def sample(tmp_path):
    m = Memory(tmp_path / "db", "p")
    coords = {"ask": (1, 0, 0), "yes": (0, 1, 0), "bad": (1, 0, 1), "more": (0, 0, 1)}
    for key in coords:
        m.record(key, key, "save")
    enc = fixture_encoder(m, coords)
    return m, m.vectors.rebuild(enc)


def signal(key, target, sign):
    return Feedback(version="1", kind="feedback", project_id="p", anchor="ask", target=target,
                    event_id=key, origin="user", observed_version=0, sign=sign, confidence=1.)


def test_local_only_then_learn_and_restore_on_retract(tmp_path):
    m, snap = sample(tmp_path)
    base = m.vectors.read(snap)
    m.evidence.add(signal("one", "yes", 1))
    local = m.projection.train(snap)
    assert local["updates"] == 0 and local["vectors"]["ask"][1] > 0
    assert local["vectors"]["more"] == [0., 0., 1.]
    m.evidence.add(signal("two", "bad", -1))
    result = m.projection.train(snap)
    assert result["updates"] == 1 and result["resumed"] == 1
    assert result["vectors"]["ask"][1] > local["vectors"]["ask"][1]
    m.evidence.add(Retract(version="1", kind="retract", project_id="p", event_id="undo", retracts="two"))
    restored = Memory(m.path, "p").projection.train(snap)
    assert restored["vectors"] == local["vectors"] and restored["resumed"] == 1
    assert restored["watermark"] > result["watermark"]
    assert m.vectors.read(snap) == base


def test_bounded_training_matches_full_replay_after_restart(tmp_path):
    m, snap = sample(tmp_path)
    other = Memory(tmp_path / "ref", "p")
    for doc in m.vectors.read(snap):
        other.record(doc.source_id, doc.source_id, "save")
    coords = {d.source_id: d.values for d in m.vectors.read(snap)}
    ref = other.vectors.rebuild(fixture_encoder(other, coords))
    for event in (signal("a", "yes", 1), signal("b", "more", -1), signal("c", "bad", -1)):
        m.evidence.add(event)
        other.evidence.add(event)
    partial = m.projection.train(snap, steps=2)
    assert not partial["complete"] and partial["watermark"] == 2
    actual = Memory(m.path, "p").projection.train(snap, steps=1)
    expected = other.projection.train(ref)
    assert actual["resumed"] == 2 and actual["complete"] and actual["updates"] == 2
    for key in coords:
        np.testing.assert_allclose(actual["vectors"][key], expected["vectors"][key], atol=1e-12, rtol=0)
    with pytest.raises(PermissionError):
        Memory(m.path, "x").projection.train(snap)
