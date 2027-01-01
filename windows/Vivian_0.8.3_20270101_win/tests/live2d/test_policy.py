from types import SimpleNamespace

import numpy as np
import pytest

from native_app import inspector_feed
from native_app.live2d import learning
from native_app.live2d.learning import Brain, examples


def independent_loss(weights, x, y, aux):
    w, b, v, c = weights
    logits = np.tanh(x @ w + b) @ v + c
    ce = np.logaddexp.reduce(logits[:, :8], axis=1) - logits[np.arange(len(y)), y]
    controls = .5 + .5 * np.tanh(logits[:, 8:] / 2)
    return np.mean(ce + np.sum((controls - aux)**2, axis=1))


def test_policy_reported_loss_and_independent_derivatives_match_the_actual_update():
    rng = np.random.default_rng(367)
    weights = [rng.normal(0, .14, size) for size in [(16, 28), 28, (28, 11), 11]]
    x, y, aux = rng.normal(size=(7, 16)), np.arange(7), rng.random((7, 3))
    updated = [w.copy() for w in weights]
    loss = learning.update(updated, x, y, aux, .32)
    eps = 1e-5
    for i, pos in [(3, 8), (3, 9), (3, 10), (2, (5, 8)), (3, 0), (2, (4, 2)), (1, 6), (0, (8, 4))]:
        actual = (weights[i][pos] - updated[i][pos]) / .32
        samples = []
        for offset in (eps, -eps):
            params = [w.copy() for w in weights]
            params[i][pos] += offset
            samples.append([independent_loss(params, x, y, aux), learning.update(params, x, y, aux, 0.)])
        reference, reported = (np.array(samples[0])-samples[1])/(2*eps)
        assert reference == pytest.approx(actual, abs=2e-9)
        assert reported == pytest.approx(actual, abs=2e-9)
    assert loss == pytest.approx(independent_loss(weights, x, y, aux), abs=1e-13)


def test_policy_cross_entropy_does_not_clip_very_unlikely_classes():
    weights = [np.zeros(shape) for shape in ((16, 28), 28, (28, 11), 11)]
    weights[-1][0] = -80
    x, y, aux = np.zeros((1, 16)), np.array([0]), np.full((1, 3), .5)
    expected = independent_loss(weights, x, y, aux)
    assert learning.update(weights, x, y, aux, 0.) == pytest.approx(expected, abs=1e-13)


def test_train_and_recover_version(tmp_path):
    brain = Brain(tmp_path)
    train, test = examples("train"), examples("test")
    assert not set(train["situations"]) & set(test["situations"])
    first = brain.train(seed=31)
    assert first["curve"][-1]["loss"] < first["curve"][0]["loss"]
    assert first["delta"] > 0 and first["samples"] > 100
    assert first["default"] == ("network" if first["accuracy"] > first["rules"] else "rules")
    sample = test["x"][0].tolist()
    result = brain.predict(sample)
    assert abs(sum(result["scores"]) - 1) < 0.001
    assert Brain(tmp_path).predict(sample) == result
    brain.feedback(sample, "comfort")
    second = brain.train(seed=31, incremental=True)
    assert second["parent"] == first["id"]
    brain.activate(first["id"])
    assert brain.predict(sample) == result


def test_stage_packet_uses_last_batch_and_history_uses_all_16(tmp_path, monkeypatch):
    packets, losses, metrics = [], [], []
    def receive(channel, phase, **values):
        if (channel, phase) == ("stage", "update"):
            packets.append(values)
    monkeypatch.setattr(inspector_feed, "_feed", SimpleNamespace(online=True, send=receive))
    original = learning.update

    def observe(weights, x, y, aux, rate, observation=None):
        losses.append(independent_loss(weights, x, y, aux))
        if observation is not None:
            before = [w.copy() for w in weights]
        loss = original(weights, x, y, aux, rate, observation)
        if observation is not None:
            changes = [(new-old).ravel() for new, old in zip(weights, before)]
            layers = [np.linalg.norm(np.concatenate(part)) / rate for part in (changes[:2], changes[2:])]
            metrics.append((layers, np.linalg.norm(np.concatenate(changes))))
        return loss

    monkeypatch.setattr(learning, "update", observe)
    brain = Brain(tmp_path)
    brain.train(seed=52)
    brain.feedback(examples("test")["x"][1].tolist(), "ponder")
    # Eight extra rows produce a 65/64 split. The stored curve is an equal mean of batch losses.
    packets.clear()
    losses.clear()
    metrics.clear()
    info = brain.train(seed=52, incremental=True)
    assert info["samples"] == 1032 and len(losses) == 41 * 16
    assert [p["steps"] for p in packets] == list(range(1, 42, 4))
    for point, packet, (layers, delta) in zip(info["curve"], packets, metrics, strict=True):
        end = packet["steps"] * 16
        assert point["epoch"] == packet["steps"] and point["objective"] == "ce+control-sse"
        assert point["loss"] == pytest.approx(np.mean(losses[end-16:end]), abs=1e-13)
        assert packet["loss"] == pytest.approx(losses[end-1], abs=1e-13)
        assert packet["delta"] == pytest.approx(delta, abs=1e-13)
        assert packet["layers"] == pytest.approx(layers, abs=1e-13)
        assert packet["grad"] == pytest.approx(np.hypot(*layers), abs=1e-13)


def test_resumed_cpu_training_matches_uninterrupted_run(tmp_path):
    ref = Brain(tmp_path / "reference")
    ref.train(seed=52)
    x = examples("test")["x"][11].tolist()

    def pause(n, *_):
        if n > 26:
            raise InterruptedError()

    target = tmp_path / "target"
    with pytest.raises(InterruptedError):
        Brain(target).train(seed=52, progress=pause, checkpoint="test")
    resumed = Brain(target)
    info = resumed.train(seed=52, checkpoint="test")
    assert info["resumed_epoch"] > 0
    assert resumed.predict(x)["scores"] == pytest.approx(ref.predict(x)["scores"])
    assert info["curve"] == ref.info["curve"]


def test_resume_untagged_checkpoint_keeps_history_without_replaying_it(tmp_path, monkeypatch):
    from native_app.live2d.profile import read, save

    ref = Brain(tmp_path / "reference")
    ref.train(seed=37)
    folder = tmp_path / "resume"
    def pause(n, *_):
        if n >= 77:
            raise InterruptedError
    with pytest.raises(InterruptedError):
        Brain(folder).train(seed=37, progress=pause, checkpoint="policy")
    path = folder / "checkpoints/policy.json"
    old = read(path)
    # Compatibility fixture with the old two-field point format. Do not re-label old values.
    for point in old["curve"]:
        point.pop("objective")
    save(path, old)
    events = []
    monkeypatch.setattr(inspector_feed, "sample", lambda *args, **kw: events.append((args, kw["steps"])))
    brain = Brain(folder)
    info = brain.train(seed=37, checkpoint="policy")
    assert info["resumed_epoch"] == 37 and info["curve"][:-1] == old["curve"]
    assert info["curve"][-1] == ref.info["curve"][-1]
    assert events == [(("stage", "update"), 41)]
    assert all(np.array_equal(a,b) for a,b in zip(ref.weights, brain.weights, strict=True))
