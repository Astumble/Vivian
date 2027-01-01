import pytest


def test_space_comparison_uses_one_candidate_pool_and_separate_selection_queries():
    from qa.variants.benchmark import compare
    a = compare(seed=23, size=64, budget=32, count=12, spaces_only=True)
    b = compare(seed=23, size=64, budget=32, count=12, spaces_only=True)
    assert a["candidate_pool"] == b["candidate_pool"] and a["winner"] == b["winner"]
    assert set(a["spaces"]) == {"dual", "graph", "single"}
    assert not set(a["selection_ids"]) & set(a["evaluation_ids"])
    assert len(a["evaluation_ids"]) == 12
    for name, row in a["spaces"].items():
        assert row["ranking"] == b["spaces"][name]["ranking"]
        assert row["budget"] == 32 and row["build_ms"] > 0 and row["median_ms"] > 0
        assert row["hit1"] <= row["hit3"] <= 12
        assert len(row["failures"]) == 12 - row["hit1"]
        for ids, pool in zip(row["ranking"], a["candidate_pool"], strict=True):
            assert len(set(ids)) == 5 and set(ids) <= set(pool) and len(set(pool)) == 32
    with pytest.raises(ValueError):
        compare(size=64, budget=65)


def test_three_geometries_by_three_directions_freeze_the_chosen_space():
    from qa.variants.benchmark import compare
    run = compare(size=32, count=8, budget=16)
    assert run["winner"] == max(run["selection"], key=run["selection"].get)
    assert set(run["ellipsoids"]) == {"shared", "separate", "temporary"}
    signatures = set()
    for table in run["ellipsoids"].values():
        assert set(table) == {"statistical", "supervised", "hybrid"}
        for row in table.values():
            assert row["space"] == run["winner"] and row["budget"] == run["budget"]
            assert row["build_ms"] > 0 and row["p95_ms"] >= row["median_ms"] > 0
            assert row["model_bytes"] > 0 and row["queries"] == 8
            for ids, pool in zip(row["ranking"], run["candidate_pool"], strict=True):
                assert len(set(ids)) == 5 and set(ids) <= set(pool)
            for miss in row["failures"]:
                assert miss["cause"] and "baseline_rank" in miss
            signatures.add(str(row["ranking"]))
    assert len(signatures) >= 3
