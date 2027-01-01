"""Off-screen workbench comparisons using fresh local BGE embeddings and a disposable DB."""
import math
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from contracts.v1 import Feedback
from native_app.local_memory import MemoryPanel
from vivian_agent.application.memory_v7 import semantic
from vivian_agent.extensions.agents.vivian import memory_for


ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture(scope="module")
def model():
    assert Path(semantic.__file__).resolve().is_relative_to(ROOT / "app/src")
    return semantic.LocalBGE(ROOT / "models/bge-small-zh-v1.5")


@pytest.fixture
def workbench(tmp_path, model, monkeypatch):
    home, project = tmp_path / "home", tmp_path / "project"
    project.mkdir()
    monkeypatch.setenv("VIVIAN_HOME", str(home))
    monkeypatch.setenv("VIVIAN_SHARED_PROJECTS", "")
    monkeypatch.setenv("VIVIAN_LEARNING_PROJECTS", "")
    registry = semantic.semantic_registry(model)
    db = memory_for(home, project, registry=registry)
    panel = MemoryPanel(SimpleNamespace(workspace=project, memory_registry=registry))
    return db, panel


def _prepare_comparison(db, panel):
    query = "展板底色"
    for key, color in (("a", "浅蓝"), ("b", "浅绿")):
        assert db.record(key, f"展板底色采用{color}。", "", note="old")
    hits = panel.request(dict(action="search", query=query))["hits"]
    assert {h["id"] for h in hits} == {"a", "b"}
    assert db.record("turn", "展板底色采用浅灰。", "", note="new", presented=hits)
    compare = dict(action="compare", note="new", anchor="turn", positive="a", negative="b", confirm=True)
    return dict(action="search", query=query), compare


def test_panel_emits_one_numeric_step_only_during_search(workbench, monkeypatch):
    db, panel = workbench
    steps = []
    monkeypatch.setattr(semantic.SemanticMemory, "_on_personal_update",
                        staticmethod(lambda **values: steps.append(values)))
    search, compare = _prepare_comparison(db, panel)
    original = panel.request(search)
    assert original["trace"]["updates"] == 0
    event = panel.request(compare)["event"]
    assert not steps
    trace = panel.request(search)["trace"]
    assert trace["engine"] == "local-bge" and trace["fallback"] is None and trace["updates"] == 1
    assert len(steps) == trace["updates"]
    step, = steps
    assert set(step) == {"steps", "loss", "grad", "delta", "val"}
    assert type(step["steps"]) is int and step["steps"] == 1
    assert all(type(step[k]) is float and math.isfinite(step[k]) for k in ("loss", "grad", "delta", "val"))
    assert 0 <= step["val"] < step["loss"]
    assert 0 < step["grad"] <= 1.000000000001
    assert step["delta"] == pytest.approx(.15 * step["grad"], abs=1e-12)
    panel.request(dict(action="retract", note="new", anchor="turn", event=event, confirm=True))
    assert panel.request(search) == original
    assert len(steps) == 1


def test_metrics_match_independent_numerical_derivative(workbench, model, monkeypatch):
    """Differentiate in projected coordinates, independently of projection.gradient."""
    db, panel = workbench
    search, compare = _prepare_comparison(db, panel)
    steps = []
    monkeypatch.setattr(semantic.SemanticMemory, "_on_personal_update",
                        staticmethod(lambda **values: steps.append(values)))
    panel.request(compare)
    assert panel.request(search)["trace"]["updates"] == 1
    actual, = steps

    # Each synthetic source is one sentence with no second message. Re-encode it locally.
    docs = model.encode([db.source(key)["messages"][0]["text"] for key in ("turn", "a", "b")])
    inputs = np.stack([v / np.linalg.norm(v) for v in docs])
    initial = np.random.default_rng(17).normal(0., 128 ** -.5, (128, inputs.shape[1]))
    projected = inputs @ initial.T

    def loss(points):
        anchor, positive, negative = points / np.linalg.norm(points, axis=1, keepdims=True)
        return max(0., .25 + anchor @ negative - anchor @ positive)

    eps = 1e-5
    derivative = np.empty_like(projected)
    for coordinate in np.ndindex(projected.shape):
        shift = np.zeros_like(projected)
        shift[coordinate] = eps
        derivative[coordinate] = (loss(projected + shift) - loss(projected - shift)) / (2 * eps)
    gradient = derivative.T @ inputs
    gradient /= max(1., np.linalg.norm(gradient))
    updated = initial - .15 * gradient
    expected = dict(loss=loss(projected), val=loss(inputs @ updated.T),
                    grad=np.linalg.norm(gradient), delta=np.linalg.norm(updated - initial))
    for key, value in expected.items():
        assert actual[key] == pytest.approx(float(value), rel=2e-8, abs=1e-10)


@pytest.mark.parametrize("mode", ["online", "offline", "gate_error", "callback_error"])
def test_observation_cannot_change_workbench_results(workbench, monkeypatch, mode):
    db, panel = workbench
    search, compare = _prepare_comparison(db, panel)
    panel.request(compare)
    unobserved = panel.request(search)
    assert unobserved["trace"]["updates"] == 1
    steps = []

    def enabled():
        if mode == "gate_error":
            raise RuntimeError("observer unavailable")
        return mode != "offline"

    def observe(**values):
        steps.append(values["steps"])
        if mode == "callback_error":
            raise RuntimeError("receiver unavailable")

    monkeypatch.setattr(semantic.SemanticMemory, "_personal_update_enabled", staticmethod(enabled))
    monkeypatch.setattr(semantic.SemanticMemory, "_on_personal_update", staticmethod(observe))
    assert panel.request(search) == unobserved
    assert steps == ([1] if mode in ("online", "callback_error") else [])


def test_each_search_counts_only_its_executed_steps(workbench, monkeypatch):
    db, panel = workbench
    search, compare = _prepare_comparison(db, panel)
    hits = panel.request(search)["hits"]
    assert db.record("turn2", "展板底色采用浅灰。", "", note="another", presented=hits)
    steps = []
    monkeypatch.setattr(semantic.SemanticMemory, "_on_personal_update",
                        staticmethod(lambda **values: steps.append(values["steps"])))
    panel.request(compare)
    panel.request(dict(compare, note="another", anchor="turn2", positive="b", negative="a"))
    assert not steps
    for _ in range(2):
        assert panel.request(search)["trace"]["updates"] == 2
    assert steps == [1, 2, 1, 2]


def test_satisfied_margin_and_sparse_fallback_do_not_invent_events(workbench, monkeypatch):
    db, panel = workbench
    phrase = "列车在火车站台停车。"
    db.record("train", phrase, "", note="old")
    db.record("paint", "红黄蓝三原色水彩颜料。", "", note="old")
    presented = panel.request(dict(action="search", query="列车停车和水彩颜料"))["hits"]
    assert {item["id"] for item in presented} == {"train", "paint"}
    db.record("turn", phrase, "", note="new", presented=presented)
    steps = []
    monkeypatch.setattr(semantic.SemanticMemory, "_on_personal_update",
                        staticmethod(lambda **values: steps.append(values["steps"])))
    panel.request(dict(action="compare", anchor="turn", note="new", positive="train",
                       negative="paint", confirm=True))
    trace = panel.request(dict(action="search", query="列车停车"))["trace"]
    assert trace["engine"] == "local-bge" and trace["updates"] == 0
    panel.request(dict(action="compare", anchor="turn", note="new", positive="paint",
                       negative="train", confirm=True))
    assert db.search("列车停车", sparse_only=True)
    assert db.trace["engine"] == "sparse" and not steps
    assert panel.request(dict(action="search", query="列车停车"))["trace"]["updates"] == 1
    assert steps == [1]


def test_anonymous_sample_reaches_in_memory_feed_without_transport(workbench, monkeypatch):
    """Use the real sample/queue boundary, never open a monitor pipe or save events."""
    from native_app import inspector_feed

    db, panel = workbench
    search, compare = _prepare_comparison(db, panel)
    feed = inspector_feed.Feed()  # No start(): only the in-process queue is under test.
    monkeypatch.setattr(inspector_feed, "_feed", feed)
    monkeypatch.setattr(semantic.SemanticMemory, "_personal_update_enabled", staticmethod(lambda: feed.online))
    monkeypatch.setattr(semantic.SemanticMemory, "_on_personal_update", staticmethod(
        lambda **values: inspector_feed.sample("memory", "update", **values)))
    panel.request(compare)
    offline = panel.request(search)
    assert feed.pending.empty()
    feed.online = True
    assert panel.request(search) == offline
    event = feed.pending.get_nowait()
    assert (event["channel"], event["phase"]) == ("memory", "update")
    assert set(event["values"]) == {"steps", "loss", "val", "grad", "delta"}
    assert event["values"]["steps"] == offline["trace"]["updates"] == 1
    assert feed.pending.empty()


def test_confidence_scales_measured_weight_change_not_gradient(workbench, monkeypatch):
    db, panel = workbench
    search, compare = _prepare_comparison(db, panel)
    steps = []
    monkeypatch.setattr(semantic.SemanticMemory, "_on_personal_update",
                        staticmethod(lambda **values: steps.append(values)))
    # Paired panel feedback has confidence 1. Use explicit events for a weaker comparison.
    for target, sign, confidence in (("a", 1, .9), ("b", -1, .75)):
        db.evidence.add(Feedback(version="1", kind="feedback", project_id=db.project,
                                 event_id=f"trial-{target}", anchor="turn", target=target,
                                 origin="test", sign=sign, confidence=confidence, observed_version=0))
    panel.request(search)
    panel.request(compare)
    panel.request(search)
    lower, full = steps
    assert lower["grad"] == full["grad"] > 0
    assert lower["loss"] == full["loss"]
    assert lower["delta"] == pytest.approx(.75 * full["delta"], abs=1e-12)
    assert full["val"] < lower["val"] < lower["loss"]
