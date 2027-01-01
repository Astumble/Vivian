import pytest
from contracts.v1 import Scope
from vivian_agent.application.memory import Memory


def setup_lab(tmp_path, maturity=1):
    m = Memory(tmp_path / "db", "demo")
    scope = Scope(version="1", project_id=m.project, readable=(m.project,), writable=(),
                  purpose="research", policy_version="v1", privacy=1)
    m.record("keep", "sample", "unchanged")
    return m, m.replay(scope, maturity=maturity)


def test_host_defaults_to_proposals_and_requires_an_e1_failure(tmp_path):
    m, lab = setup_lab(tmp_path)
    study = lab.research()
    record = study.run("boundary")
    assert record["state"] == "proposed" and record["reason"] == "PROPOSAL_ONLY"
    assert record["baseline"] == 0 and record["hypothesis"] and record["attempts"] == 0
    assert set(record["candidate"]) == {"leaves"} and record["candidate"]["leaves"] == 2
    record["candidate"]["leaves"] = 100
    assert study.history("PROPOSAL_ONLY")[0]["candidate"]["leaves"] == 2
    with pytest.raises(ValueError):
        study.run("unknown")
    with pytest.raises(TypeError):
        study.run("boundary", code="pass")
    assert ("read", "E1", "forest") in lab.audit()
    with pytest.raises(PermissionError):
        m.replay(Scope(version="1", project_id="demo", readable=("demo",), writable=(),
            purpose="research", policy_version="v1", privacy=1), maturity=0).research().run("boundary")


def test_isolated_parameter_trial_reports_negative_result_and_enforces_quota(tmp_path):
    m, lab = setup_lab(tmp_path)
    initial = m.source("keep"), m.search("sample"), m.engine, m.vectors.active()
    trial = lab.research(allow_fixed_worker=True, max_attempts=2)
    passed = trial.run("boundary")
    assert passed["state"] == "measured" and passed["matched"] == 1
    assert passed["attempts"] == 1
    failed = trial.run("cross")
    assert failed["matched"] == 0 and failed["state"] == "failed"
    assert trial.history("NEIGHBOR_MISSED") == [failed]
    assert trial.run("boundary")["reason"] == "LIMIT"
    assert initial == (m.source("keep"), m.search("sample"), m.engine, m.vectors.active())
    assert not list(tmp_path.glob("*.py"))
    for bad in (True, 0, 10000):
        with pytest.raises(ValueError):
            lab.research(allow_fixed_worker=True, max_attempts=bad)


def test_timeout_records_reason_and_consumes_the_attempt(tmp_path):
    _, lab = setup_lab(tmp_path)
    trial = lab.research(allow_fixed_worker=True, max_attempts=1, timeout_ms=1)
    timed = trial.run("boundary")
    assert timed["state"] == "failed" and trial.history("TIMEOUT") == [timed]
    assert trial.run("boundary")["reason"] == "LIMIT"
    for _ in range(40):
        trial.run("cross")
    assert len(trial.history()) == 32
    with pytest.raises(ValueError):
        lab.research(timeout_ms=0)
