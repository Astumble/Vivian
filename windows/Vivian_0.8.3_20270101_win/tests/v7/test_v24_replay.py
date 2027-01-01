import pytest
from contracts.v1 import Scope
from vivian_agent.application.memory import Memory


def scope(project="p", purpose="research", privacy=2):
    return Scope(version="1", project_id=project, readable=(project,), writable=(),
                 purpose=purpose, privacy=privacy, policy_version="v1")


@pytest.mark.parametrize("stage", range(5))
def test_stage_ceiling_and_exact_authorization(tmp_path, stage):
    m = Memory(tmp_path / "db", "p")
    lab = m.replay(scope(), maturity=stage)
    for level in range(5):
        name = f"E{level}"
        if level <= min(stage, 1):
            assert list(lab.read(name, "dense"))
        else:
            with pytest.raises(PermissionError):
                list(lab.read(name, "dense"))
    with pytest.raises(PermissionError):
        lab.grant("E" + str(stage + 1), "dense")
    with pytest.raises(PermissionError):
        list(lab.read("E5", "dense"))
    if stage >= 2:
        lab.grant(f"E{stage}", "dense")
        with pytest.raises(PermissionError):
            list(lab.read(f"E{stage}", "forest"))
        with pytest.raises(PermissionError):
            list(lab.read(f"E{stage}", "upload"))
        if stage < 4:
            assert list(lab.read(f"E{stage}", "dense"))
        else:
            with pytest.raises(PermissionError):
                list(lab.read("E4", "dense"))


def test_revocation_stops_open_streams_and_audit_is_content_free(tmp_path):
    m = Memory(tmp_path / "db", "p")
    lab = m.replay(scope(), maturity=3)
    lab.grant("E2", "projection")
    stream = lab.read("E2", "projection")
    first = next(stream)
    assert "[已脱敏]" in first.text and "example.invalid" not in first.text
    lab.revoke("E2", "projection")
    lab.grant("E2", "projection")
    with pytest.raises(PermissionError):
        next(stream)
    assert len(list(lab.read("E2", "projection"))) == 2
    restricted = m.replay(scope(privacy=1), maturity=3)
    restricted.grant("E3", "forest")
    copy, = restricted.read("E3", "forest")
    assert "端口" in copy.text
    with pytest.raises(AttributeError):
        copy.text = "modified"
    with pytest.raises(PermissionError):
        list(lab.read("E3", "forest"))
    for invalid in (scope("else"), scope(purpose="recall")):
        with pytest.raises(PermissionError):
            m.replay(invalid)
    assert "revoke" in str(lab.audit()) and "联系" not in str(lab.audit())
    assert all(len(entry) == 3 for entry in lab.audit())


def test_shadow_only_returns_aggregates_and_never_accepts_commands(tmp_path):
    m = Memory(tmp_path / "db", "p")
    m.record("official", "首字延迟", "正式答案")
    m.scheduler.enqueue("pending", "organize", offline=True)
    before = m.source("official"), m.search("首字延迟"), m.scheduler.status("pending"), m.engine
    lab = m.replay(scope(), maturity=4)
    with pytest.raises(PermissionError):
        lab.shadow("dense")
    for name in ("dense", "forest", "projection"):
        lab.grant("E4", name)
        metrics = lab.shadow(name)
        assert set(metrics) == {"count", "matched"} and metrics["count"] == 2
        assert 0 <= metrics["matched"] <= 2
        lab.revoke("E4", name)
        with pytest.raises(PermissionError):
            lab.shadow(name)
    with pytest.raises(TypeError):
        lab.shadow("dense", tools={"replace": True})
    assert before == (m.source("official"), m.search("首字延迟"), m.scheduler.status("pending"), m.engine)
