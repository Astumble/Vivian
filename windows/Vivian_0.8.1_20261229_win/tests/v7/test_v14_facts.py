import pytest
from vivian_agent.application.memory import Memory


def test_fact_granularity_and_history(tmp_path):
    m = Memory(tmp_path / "facts", "project")
    m.record("old", "服务参数", "端口 4173，主题 靛蓝")
    m.record("new", "服务参数", "端口 8123")
    for key, value in [("port", "4173"), ("theme", "靛蓝")]:
        m.facts.put("old", key, value, since="2026-01-01", confirmed=True)
    m.facts.put("new", "port", "8123", since="2026-02-01", confirmed=True)
    fresh = Memory(m.path, "project")
    current, = fresh.facts.resolve("port", at="2026-03-01")
    assert current["value"] == "8123" and not current["conflict"]
    assert fresh.facts.resolve("theme")[0]["value"] == "靛蓝"
    past, = fresh.facts.resolve("port", at="2026-01-31")
    assert past["value"] == "4173"
    assert fresh.segments.text(past["evidence"]) == "4173"
    assert fresh.facts.resolve("port", at="2025-12-31") == []
    assert Memory(m.path, "other").facts.resolve("port") == []


def test_conflict_expiry_decay_and_provenance(tmp_path):
    m = Memory(tmp_path / "facts", "project")
    m.record("a", "项目", "紫色")
    m.record("b", "项目", "青色")
    m.facts.put("a", "color", "紫色", since="2026-01-01", kind="preference")
    m.facts.put("b", "color", "青色", since="2026-01-01", kind="temporary", until="2026-03-01")
    both = m.facts.resolve("color", at="2026-02-01")
    assert [r["value"] for r in both] == ["紫色", "青色"]
    assert all(r["conflict"] for r in both)
    assert both[0]["freshness"] > both[1]["freshness"]
    assert not m.facts.resolve("color", at="2026-03-01")[0]["conflict"]
    with pytest.raises(ValueError):
        m.facts.put("b", "color", "杜撰", since="2026-01-01")
    with pytest.raises(ValueError):
        m.facts.put("a", "color", "紫色", since="2026-01-01", until="2026-01-01")
    with pytest.raises(KeyError):
        Memory(m.path, "other", shared=["project"]).facts.put("a", "color", "紫色", since="2026-01-01")
