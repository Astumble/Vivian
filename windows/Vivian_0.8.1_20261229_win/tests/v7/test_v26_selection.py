import pytest


def row(hit1=10, hit3=12, p95=10., **changes):
    record = dict(hit1=hit1, hit3=hit3, answered=16, no_answer=4, false_recalls=1,
                  p95_ms=p95, peak_bytes=1024, violations=[], critical_losses=[],
                  recovered=True, stable=True, intact=True, privacy=True, cost_micro_cny=0)
    return {**record, **changes}


def test_gate_precedes_frontier_and_never_grants_release():
    from qa.selection import select
    trial = select({"sparse": row(), "fast": row(p95=2), "recall": row(hit3=15),
                    "leak": row(16, 16, 1, violations=["PROJECT_DENIED"]),
                    "unstable": row(16, 16, 1, recovered=False),
                    "loss": row(16, 16, 1, critical_losses=["case"]),
                    "paid": row(16, 16, 1, cost_micro_cny=1),
                    "regressed": row(9, 15, 1), "slow": row(p95=30)})
    assert trial["frontier"] == ["fast", "recall"]
    assert trial["profiles"] == {"interactive": "fast", "quality": "recall"}
    assert set(trial["rejected"]) == {"leak", "unstable", "loss", "paid", "regressed"}
    assert trial["release"] is None and trial["approval"] is False


def test_missing_evidence_and_bad_denominators_are_not_success():
    from qa.selection import select
    incomplete = row()
    del incomplete["privacy"]
    decision = select({"sparse": row(), "missing": incomplete, "nan": row(p95=float("nan")),
                       "empty": row(answered=0), "mismatch": row(no_answer=3),
                       "bad": row(hit1=14, hit3=10), "unknown": row(violations=None)})
    assert decision["frontier"] == ["sparse"]
    assert len(decision["rejected"]) == 6
    assert not decision["release"] and not decision["profiles"]
    assert not select({"sparse": row(stable=False), "candidate": row()})["profiles"]
    assert select({})["frontier"] == []


def test_frozen_plan_binds_rules_build_data_and_parameters(tmp_path):
    import json
    from qa.selection.evaluator import freeze, validate
    path = tmp_path / "plan.json"
    plan = freeze(path)
    assert validate(path) == plan and plan["split"] == "holdout"
    assert set(plan["engines"]) == {"sparse", "personal-lite", "personal-v1", "fusion", "fusion-ellipse"}
    assert plan["tuning"] == "dev" and plan["k"] == 5 and not plan["release_allowed"]
    with pytest.raises(FileExistsError):
        freeze(path)
    for key in ("policy", "data", "weights", "code", "engines"):
        path.write_text(json.dumps({**plan, key: {}}), encoding="utf8")
        with pytest.raises(ValueError, match="PLAN_CHANGED"):
            validate(path)


def test_blind_worker_receives_no_labels_and_ranks_consistently():
    from qa.selection.evaluator import make_plan, request, run_worker
    from qa.retrieval.corpus import load_inputs
    sources, questions = load_inputs("dev")
    plan = make_plan()
    for name in ("sparse", "fusion-ellipse"):
        payload = request(plan, name, sources, questions[:3])
        assert all(set(q) == {"project", "query"} for q in payload["queries"])
        assert not {"policy", "thresholds", "gold", "labels", "weights_file", "release_allowed"} & payload.keys()
        assert all(set(s) == {"project", "id", "prompt", "answer"} for s in payload["sources"])
        run = run_worker(payload)
        assert run["rankings"][2][0] == "s88"
        assert run["stable"] and run["recovered"] and run["privacy"] and run["intact"]
        assert run["p95_ms"] >= run["median_ms"] > 0 and run["peak_bytes"] > 0
    with pytest.raises(ValueError):
        request(plan, "plugin.py", sources, questions)


def test_controller_owns_scope_checks_and_per_case_losses():
    from qa.selection.evaluator import assess
    from qa.retrieval.corpus import load_inputs, load_gold
    sources, questions = load_inputs("dev")
    sample = [q for q in questions if q.id in ("D03", "D05", "D14")]
    base = [["s88"], [], ["s40", "s78"]]
    candidate = [["s97","s88"], ["s81"], []]
    result = assess(sources, sample, load_gold("dev"), candidate, base)
    assert result["critical_losses"] == ["D03","D14"]
    assert "PROJECT_DENIED" in result["violations"]
    assert result["false_recalls"] == 1
    assert result["failures"][0]["baseline_rank"] == 1
    with pytest.raises(ValueError, match="INVALID_RANKING"):
        assess(sources, sample, load_gold("dev"), [["s88","s88"], [], []], base)


def test_report_is_bound_to_inputs_and_cannot_become_approval(tmp_path):
    from qa.selection.evaluator import make_plan, seal, verify
    from contracts.v1 import Evaluation
    plan = make_plan()
    report = seal(plan, {"sparse": row()}, "dev")
    assert verify(report, plan)
    wire = Evaluation.model_validate(report["evaluations"]["sparse"])
    assert wire.fallback_id == "sparse" and wire.profile == "sparse"
    assert report["decision"]["release"] is None
    report["results"]["sparse"]["hit1"] += 1
    with pytest.raises(ValueError):
        verify(report, plan)
