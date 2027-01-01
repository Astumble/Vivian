from test_agent_startup import job_for
from test_commands_runtime import _Completion, _ModelServer
from vivian_agent.extensions.agents import engine, review


def test_one_turn_two_model_steps_only_export_measurements(monkeypatch, tmp_path):
    for name in ("LOCALAPPDATA","APPDATA","USERPROFILE","VIVIAN_HOME","TEMP","TMP"):
        (tmp_path / name).mkdir()
        monkeypatch.setenv(name, str(tmp_path / name))
    monkeypatch.setattr(review, "_settings_file", None)
    monkeypatch.setenv("VIVIAN_API_KEY", "local-fixture")
    project = tmp_path / "project"
    project.mkdir()
    steps, groups = [], []
    job = job_for(True, [])
    def capture(group, phase, **numbers):
        groups.append(group)
        steps.append((phase,numbers))
    monkeypatch.setattr(engine, "on_measurement",
                        capture)
    call = ("conversation", dict(op="history", args=dict(limit=1)))
    with _ModelServer([_Completion("", tool_call=call), _Completion("fixture-result")]) as stub:
        monkeypatch.setenv("VIVIAN_BASE_URL", stub.url)
        result = engine.execute(job, project, tmp_path / "runtime", "synthetic",
                                lambda: None, ("synthetic",0,0,"safe"))
        assert result == "fixture-result" and len(stub.captured()) == 2
    stages = [name for name,v in steps]
    assert stages[:3] == ["boot", "ready", "submit"]
    assert stages.count("step") == stages.count("reply") == 2
    assert set(groups)=={job.state["turn_id"][:12]}
    assert all(type(v) in (float,int) for phase,values in steps for v in values.values())
    answers = [v for p,v in steps if p=="reply"]
    assert all(type(a["ms"]) is int and a["ms"]>=0 for a in answers)
    assert answers[-1]["output"] == 14 and answers[-1]["outTokens"] == 32
    assert answers[-1]["inTokens"] == 10000 and answers[-1]["ms"] >= 0


def test_prepare_context_once_before_sending_and_recheck_scope(tmp_path, monkeypatch):
    import pytest
    monkeypatch.setattr(review, "_settings_file", None)
    monkeypatch.setenv("VIVIAN_API_KEY", "local-fixture")
    project=tmp_path / "workspace"
    project.mkdir()
    prepared=[]
    def prepare():
        prepared.append(True)
        return "never submit after revocation"
    def check():
        if prepared:
            raise PermissionError("scope changed")
    with _ModelServer([_Completion("unexpected")]) as stub:
        monkeypatch.setenv("VIVIAN_BASE_URL",stub.url)
        with pytest.raises(PermissionError, match="scope changed"):
            engine.execute(job_for(True, []), project, tmp_path / "runtime", prepare, check,
                           ("synthetic",0,0,"safe"))
        assert prepared==[True] and not stub.captured()
