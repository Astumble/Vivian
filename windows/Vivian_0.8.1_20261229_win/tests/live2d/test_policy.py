from native_app.live2d.learning import Brain, examples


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


def test_resumed_cpu_training_matches_uninterrupted_run(tmp_path):
    import pytest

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
