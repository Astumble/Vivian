"""用离线输入覆盖版本、外部来源及实验环境的边界。"""
import json
import pytest
from vivian_agent.cli import versioning_cli
from vivian_agent.evolution import discovery, isolation
from vivian_agent.evolution.budget import BudgetLimits
from vivian_agent.versioning.selfcheck import SelfCheck


def test_recovery_and_verify(tmp_path, capsys):
    trial = SelfCheck(tmp_path)
    try:
        report = trial.run()
        assert report["passed"] == report["total"] and not report["failedSteps"]
        capsys.readouterr()
        args = ["--managed", str(trial.layout.managed), "--store", str(trial.layout.root)]
        assert versioning_cli.main([*args, "verify", "--tree"]) == 0
        result = json.loads(capsys.readouterr().out)
        assert not result["archiveProblems"] and result["version"] == "0002-candidate"
        assert "treeProblems" in result
    finally:
        trial.cleanup()


@pytest.mark.parametrize("fail", [False, True])
def test_editable_install_fallback(tmp_path, monkeypatch, fail):
    def run(*args, **kwargs):
        if fail:
            raise isolation.IsolationError("fake installer")
        return {"returncode": 0, "log_tail": []}

    monkeypatch.setattr(isolation, "_run_cli", run)
    mode, log = isolation._install_project("uv", tmp_path, tmp_path / "log", {})
    assert mode == ("pth-fallback" if fail else "uv-pip-editable")
    assert log["returncode"] == 0
    assert bool(list(tmp_path.rglob("zz-fusion-tree.pth"))) == fail


def test_discovery_injection_and_budget(tmp_path, monkeypatch):
    def offline(url, tracker, **kwargs):
        if url.startswith(discovery.NPM_API):
            raise OSError("private-demo-only")
        if url.startswith(discovery.HF_API):
            return 200, [{"id": "sample", "downloads": 1200}]
        return 200, {"text": "<entry><id>https://example.invalid</id><title>demo</title>"}

    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    default_get = discovery._http_get
    options = dict(config={"enabled_sources": ["npm", "huggingface", "arxiv"]},
                   http_get=offline, out_dir=tmp_path)
    result = discovery.discover(BudgetLimits(), **options)
    assert result["sources"] == {"huggingface": 1, "arxiv": 1}
    assert result["errors"] and "private-demo-only" not in str(result)
    assert discovery._http_get is default_get
    short = discovery.discover(BudgetLimits(max_sources=1), **options)
    assert short["stopped_by_budget"] and short["sources_skipped"]
