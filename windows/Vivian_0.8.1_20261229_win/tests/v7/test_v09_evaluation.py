"""Only synthetic development/legacy queries are run during routine tests."""
import pytest
from qa.benchmarks import evaluation as bench


def test_reproduce_legacy_and_measure_failures():
    result = bench.evaluate("legacy")
    assert set(result) == {"sparse", "personal-v1", "personal-lite"}
    for run in result.values():
        assert (run["answered"], run["hit1"], run["hit3"]) == (16, 10, 10)
        assert run["no_answer"] == 0 and run["false_rate"] is None
        assert run["warm_p95_ms"] >= run["warm_median_ms"] > 0
        assert run["build_ms"] > 0 and run["first_query_ms"] > 0 and run["python_peak_bytes"] > 0
        assert {f["id"] for f in run["failures"]} == {"L09","L11","L12","L13","L14","L15"}
        assert all(f["cause"] and "baseline_rank" in f for f in run["failures"])


def test_answerless_separate_from_hits():
    metrics = bench.score({"a": "x", "b": "y", "c": None, "d": None},
                          {"a": ["x"], "b": ["z","y"], "c": [], "d": ["x"]})
    assert (metrics["hit1"], metrics["hit3"], metrics["answered"]) == (1, 2, 2)
    assert metrics["no_answer"] == 2 and metrics["false_rate"] == .5
    assert [f["id"] for f in metrics["failures"]] == ["b", "d"]


def test_holdout_cannot_run_unfrozen_or_with_changed_rules():
    with pytest.raises(ValueError, match="FROZEN_PLAN_REQUIRED"):
        bench.evaluate("holdout")
    with pytest.raises(ValueError, match="FROZEN_PLAN_REQUIRED"):
        bench.evaluate("holdout", plan={**bench.frozen_plan(), "k": 1})
