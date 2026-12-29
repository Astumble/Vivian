import numpy as np
import pytest


@pytest.mark.parametrize("growth", ["top", "bottom", "hybrid"])
def test_same_space_visit_cap_exact_limit_and_update(growth):
    from qa.routing import AxisTree, exact
    points = np.random.default_rng(7).normal(size=(65, 6))
    points[1] = points[0]
    tree = AxisTree(points, growth, leaf_size=6)
    query = points[0].copy()
    expected = sorted(range(len(points)), key=lambda i: np.linalg.norm(points[i]-query))[:5]
    assert exact(points, query)["ids"] == expected
    for strategy in ("fixed", "adaptive"):
        result = tree.search(query, 15, strategy)
        assert 5 <= result["visited"] <= 15 and len(set(result["ids"])) == 5
        full = tree.search(query, len(points), strategy)
        assert full["ids"] == expected and full["visited"] == len(points)
    changed = tree.append(query)
    assert changed.search(query, 66, "fixed")["ids"][:3] == [0, 1, 65]
    assert tree.search(query, 65, "adaptive")["ids"] == expected
    with pytest.raises(ValueError):
        tree.search(query, 0, "fixed")


def test_summary_compares_equal_budgets_and_exposes_boundary_errors():
    from qa.routing.benchmark import measure
    report = measure(128)
    assert report["size"] == 128 and report["exact"]["visited"] == 128
    assert len(report["runs"]) == 18
    assert {r["budget"] for r in report["runs"]} == {16, 32, 128}
    assert {r["growth"] for r in report["runs"]} == {"top", "bottom", "hybrid"}
    for run in report["runs"]:
        assert run["max_visited"] <= run["budget"]
        assert set(run["groups"]) == {"ordinary", "boundary", "cross"}
        if run["budget"] == 128:
            assert run["recall5"] == 1 and not run["failures"]
        assert run["build_ms"] > 0 and run["update_ms"] > 0 and run["p95_ms"] > 0
    assert any(f["group"] == "cross" for r in report["runs"] for f in r["failures"])


def test_compare_only_visible_forest_members_in_the_same_personal_space(tmp_path):
    from qa.routing import compare_forest
    from contracts.v1 import Scope
    from vivian_agent.application.memory import Memory
    from vivian_agent.application.memory_v7 import Context, encoder
    m = Memory(tmp_path / "db", "demo")
    for i in range(9):
        m.record(f"s{i}", f"topic{i}", "ok")
    m.record("private", "topic0", "仅限本地")
    Memory(m.path, "other").record("foreign", "topic0", "ok")
    scope = Scope(version="1", project_id="demo", readable=("demo",), writable=("demo",),
                  purpose="learn", policy_version="test", privacy=2)
    snap = m.vectors.rebuild(encoder.hash_encoder(Context(m.path, scope, {})))
    m.forest.grow(snap, roots=["s1", "s2"])
    results = compare_forest(m, snap, "s0", budget=8)
    assert len(results) == 6
    for row in results:
        assert row["visited"] == 8 and row["recall5"] == 1
        assert row["ids"] == row["exact"]
        assert not {"s0", "private", "foreign"}.intersection(row["ids"])
