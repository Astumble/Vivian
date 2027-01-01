import numpy as np
import pytest
from contracts.v1 import Feedback, Retract, Scope
from vivian_agent.application.memory import Memory
from vivian_agent.application.memory_v7.encoder import LocalEncoder


def test_personal_axis_explanation_and_retraction(tmp_path):
    m = Memory(tmp_path / "db", "p")
    coords = {"q": (0, 0, 1), "a": (1, 0, 0), "b": (-1, 0, 0),
              "c": (0, 1, 0), "d": (0, -1, 0), "n": (1, 0, 0)}
    scope = Scope(version="1", project_id="p", readable=("p",), writable=("p",),
                  purpose="learn", policy_version="fixture", privacy=2)
    def fixed(text):
        return coords[text.split()[0]]
    for key in coords:
        m.record(key, key, "sample")
    snap = m.vectors.rebuild(LocalEncoder(scope, "fixed", "v1", 3, fixed, fixed))
    for key in "abcd":
        m.evidence.add(Feedback(version="1", kind="feedback", project_id="p", anchor="q",
            target=key, event_id=key, sign=1, origin="user", observed_version=0,
            confidence=1. if key in "ab" else .5))
    initial = m.metric.fit(snap, "q")
    x, y = initial.explain([1, 0, 0]), initial.explain([0, 1, 0])
    assert x["distance2"] < y["distance2"]
    assert x["distance2"] == pytest.approx(x["residual"] + sum(x["contributions"]))
    assert initial.variance == pytest.approx([2/3, 1/3])
    m.evidence.add(Feedback(version="1", kind="feedback", project_id="p", anchor="q",
        target="n", event_id="negative", sign=-1, origin="user", observed_version=0, confidence=1.))
    changed = m.metric.fit(snap, "q")
    assert not np.allclose(initial.weights, changed.weights)
    m.evidence.add(Retract(version="1", kind="retract", project_id="p", event_id="undo", retracts="negative"))
    assert m.metric.fit(snap, "q").weights == pytest.approx(initial.weights)
    with pytest.raises(PermissionError):
        Memory(m.path, "other").metric.fit(snap, "q")


def test_degenerate_inputs_and_tied_axes_never_pick_arbitrary_directions():
    from vivian_agent.application.memory_v7.metric import fit_local
    for rows in ([[1, 0]], [[0, 0]]*3, [[1, 0], [2, 0], [3, 0]]):
        model = fit_local([1, 0], [(v, 1) for v in rows], [])
        assert model.fallback and model.explain([3, 4])["distance2"] == 25
        assert model.explain([0, 0])["distance2"] == 0
    rows = [([1, 0], 1), ([-1, 0], 1), ([0, 1], 1), ([0, -1], 1)]
    model = fit_local([1, 0], rows, [([0, 1], 1)], rank=1)
    assert model.fallback and model.explain([1, 0])["distance2"] == model.explain([0, 1])["distance2"]
    tied = fit_local([1, 0], rows, [([0, 1], 1)])
    assert tied.weights[0] == pytest.approx(tied.weights[1])
    with pytest.raises(ValueError):
        fit_local([1, 0], rows, [], rank=9)
    big = np.random.default_rng(20).normal(size=(32, 128))
    low = fit_local(big[0], [(p, 1) for p in big], [])
    assert low.axes.shape == (8, 128) and low.axes.base is None
    assert low.axes.nbytes + low.variance.nbytes + low.weights.nbytes <= 8320
