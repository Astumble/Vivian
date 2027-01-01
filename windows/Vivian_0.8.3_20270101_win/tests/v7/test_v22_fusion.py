from dataclasses import replace
import pytest
from contracts.v1 import Scope, Evidence
from vivian_agent.application.memory import Memory
from vivian_agent.application.memory_v7.encoder import LocalEncoder


def fixture(m):
    scope = Scope(version="1", project_id=m.project, readable=(m.project,), writable=(m.project,),
                  purpose="learn", privacy=2, policy_version="test")
    def embed(text):
        if "光谱" in text:
            return (1, 1, 0)
        if "冒字" in text or "首字" in text:
            return (1, 0, 0)
        if "声音" in text:
            return (0, 1, 0)
        return (0, 0, 1)
    return LocalEncoder(scope, "fixture", "1", 3, embed, embed)


def test_code_survives_failure_with_visible_evidence_and_explanation(tmp_path):
    m = Memory(tmp_path / "db", "p")
    m.record("ok", "故障", "重试 IDX-204")
    m.record("private", "IDX-204", "仅限本地")
    m.record("email", "IDX-204", "name@example.invalid")
    other = Memory(m.path, "other")
    other.record("other", "IDX-204", "另一个项目")
    enc = fixture(m)
    m.vectors.rebuild(enc)
    def broken(_):
        raise RuntimeError("secret debug text")
    failed = replace(enc, encode_query=broken, scope=enc.scope.model_copy(update={"privacy": 1}))
    result = m.fusion.search("IDX-204", failed)
    assert "ENCODER_FAILED" in result["degraded"] and "secret debug" not in str(result)
    hit, = result["hits"]
    assert hit["id"] == "ok" and hit["contributions"]["exact"] > 0
    assert hit["score"] == pytest.approx(sum(hit["contributions"].values()))
    assert any("IDX-204" in m.segments.text(Evidence.model_validate(ref)) for ref in hit["sources"])
    with pytest.raises(PermissionError):
        m.fusion.search("IDX-204", fixture(other))


def test_paraphrase_personal_tree_and_cross_domain_history(tmp_path):
    m = Memory(tmp_path / "db", "p")
    m.record("time", "性能", "首字延迟")
    m.record("audio", "声音", "采样率")
    m.record("mix", "光谱", "混合实验")
    m.record("child", "显示", "屏幕设置", parent="time")
    m.record("secret", "显示", "仅限本地", parent="time")
    enc = fixture(m)
    snap = m.vectors.rebuild(enc)
    m.forest.grow(snap, roots=["time", "audio"])
    f = m.fusion
    f.prepare(snap)
    result = f.search("多久开始冒字", enc)
    hits = {h["id"]: h for h in result["hits"]}
    assert len(hits) == len(result["hits"]) and "secret" not in hits
    assert result["hits"][0]["id"] == "time"
    assert set(hits["time"]["routes"]) >= {"dense", "personal", "tree"}
    assert hits["mix"]["routes"]["tree"] == pytest.approx(.5)
    assert hits["child"]["routes"]["graph"] > 0
    assert hits["time"]["snapshot_id"] == snap.snapshot_id
    assert all(h["sources"] and h["score"] == pytest.approx(sum(h["contributions"].values()))
               for h in hits.values())
    m.record("new", "hello", "world")
    assert "STALE_PROFILE" in f.search("多久开始冒字", enc)["degraded"]


def test_explicit_fact_date_excludes_future_and_resolves_conflicts(tmp_path):
    m = Memory(tmp_path / "db", "p")
    for key, value, date, confirmed in (("old", "4173", "2025-01-01", True),
            ("new", "8123", "2025-02-01", True), ("alt", "9999", "2025-02-02", False)):
        m.record(key, "端口决定", "端口 " + value)
        m.facts.put(key, "port", value, since=date, confirmed=confirmed, kind="decision")
    f = m.fusion
    old, = f.search("端口", fact="port", at="2025-01-15")["hits"]
    assert old["id"] == "old" and old["contributions"]["time"] > 0
    assert "4173" in old["summary"] and not old["conflict"]
    now = f.search("端口", fact="port", at="2025-02-03")["hits"]
    assert {h["id"] for h in now} == {"new","alt"} and all(h["conflict"] for h in now)
    assert not f.search("端口", fact="port", at="2024-12-31")["hits"]
    assert not f.search("端口", fact="missing")["hits"]


def test_exposure_is_neutral_and_signed_correction_can_be_undone(tmp_path):
    m = Memory(tmp_path / "db", "p")
    m.record("a", "图集", "处理")
    m.record("b", "图集", "处理")
    baseline = m.fusion.search("图集")["hits"]
    m.record("q", "请求", "记录", presented=m.search("图集"))
    assert m.fusion.search("图集", anchor="q")["hits"] == baseline
    event = m.feedback("q", "b", "a", source="user")
    corrected = m.fusion.search("图集", anchor="q")["hits"]
    assert corrected[0]["id"] == "b" and corrected[0]["contributions"]["feedback"] > 0
    assert corrected[0]["feedback"]["origin"] == "user"
    m.retract(event)
    assert m.fusion.search("图集", anchor="q")["hits"] == baseline
    with pytest.raises(PermissionError):
        m.fusion.search("图集", anchor="unknown")


def test_development_calibration_is_bounded_and_holdout_is_rejected(tmp_path):
    from qa.benchmarks.fusion import calibrate
    with pytest.raises(ValueError, match="DEV_ONLY"):
        calibrate("holdout")
    result = calibrate("dev")
    assert result["split"] == "dev" and result["configurations"] > 1
    assert result["fitted"]["answered"] == 16 and result["fitted"]["no_answer"] == 4
    assert all(0 <= v <= 2 for v in result["weights"].values())
    m = Memory(tmp_path / "db", "p")
    m.record("a", "IDX-204", "处理")
    hits = m.fusion.search("IDX-204", weights=result["weights"])["hits"]
    assert hits[0]["id"] == "a"
    for value in (float("nan"), -1, True, 3):
        with pytest.raises(ValueError):
            m.fusion.search("IDX-204", weights={**result["weights"], "dense": value})
