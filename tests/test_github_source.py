"""Source distribution tests run only against a synthetic project."""
from pathlib import Path
import zipfile
import pytest

from scripts import github_source as source


@pytest.fixture
def project(tmp_path):
    for name in source.FOLDERS:
        (tmp_path / name).mkdir(parents=True)
    for name in (*source.FILES, *(source.LIB + name for name in source.LIBS), "src/main.py"):
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("ok")
    return tmp_path


def test_github_source_export(project):
    for name in ("Workspace/body.md", "UserData/x.py", "docs/planning/project.md", "src/build/x.py"):
        p = project / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("private")
    output = project / "source.zip"
    result = source.export(project, output)
    assert "src/main.py" in result and len(result) == 1 + len(source.FILES) + len(source.LIBS)
    with zipfile.ZipFile(output) as z:
        assert set(result) == set(z.namelist())
    with pytest.raises(FileExistsError):
        source.export(project, output)
    source.export(project, project / "second.zip")
    assert output.read_bytes() == (project / "second.zip").read_bytes()


@pytest.mark.parametrize("name", ["src/.env.local", "tests_ours/note.zip", "src/log.txt", "scripts/test.py"])
def test_github_source_reject(project, name):
    (project / name).write_text("sk-" + "a" * 32)
    with pytest.raises(ValueError):
        source.export(project, project / "source.zip")
    assert not (project / "source.zip").exists()


def test_github_source_workflow():
    import yaml
    workflow = Path(__file__).resolve().parents[1] / ".github/workflows/windows.yml"
    config = yaml.load(workflow.read_text("utf8"), Loader=yaml.BaseLoader)
    assert config["permissions"] == {"contents": "read"}
    assert set(config["on"]) == {"push", "pull_request", "workflow_dispatch"}
    steps = config["jobs"]["windows"]["steps"]
    assert steps[0]["with"]["persist-credentials"] == "false"
    assert all(len(s["uses"].split("@")[1]) == 40 for s in steps if "uses" in s)
    assert steps[-1]["run"] == "./scripts/ci.ps1"
