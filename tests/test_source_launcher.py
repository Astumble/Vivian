"""Exercise the actual Explorer entry without installing dependencies or opening a window."""
import os
from pathlib import Path
import shutil
import subprocess
import venv

import pytest


pytestmark = pytest.mark.skipif(os.name != "nt", reason="Windows CMD launcher")


def run_cmd(app):
    # Reproduce Explorer without the additional executables in a developer shell.
    env = {**os.environ, "USERPROFILE": str(app), "PATH": os.environ["SystemRoot"] + r"\System32"}
    return subprocess.run(
        [os.environ["COMSPEC"], "/d", "/c", "call", str(app / "start-vivian-agent.cmd")],
        cwd=app.parent, env=env, input=b"\r\n", capture_output=True, timeout=25,
        creationflags=subprocess.CREATE_NO_WINDOW,
    )


def test_double_click_without_pwsh(tmp_path):
    app = tmp_path / "source & files"
    app.mkdir()
    name = "start-vivian-agent.cmd"
    shutil.copyfile(Path(__file__).resolve().parents[1] / name, app / name)
    missing = run_cmd(app)
    assert missing.returncode == 1 and b"Setup failed" in missing.stdout
    venv.EnvBuilder(with_pip=False).create(app / ".venv")
    site = app / ".venv/Lib/site-packages"
    (site / "jsonschema.py").touch()
    (site / "langgraph.py").touch()
    (site / "PySide6.py").write_text("QtWebEngineWidgets = True", encoding="ascii")
    native = app / "native_app"
    native.mkdir()
    (native / "__init__.py").touch()
    entry = native / "commercial.py"
    entry.write_text(
        "import sys, pathlib\n"
        "assert sys.argv[1] == '--workspace'\n"
        "assert pathlib.Path(sys.argv[2]) == pathlib.Path('.fusion-dev/Workspace')\n"
        "print('desktop reached')\n",
        encoding="ascii",
    )
    # An existing pre-upgrade environment must also trigger dependency sync.
    outdated = run_cmd(app)
    assert outdated.returncode == 1 and b"Setup failed" in outdated.stdout
    (site / "openai.py").touch()
    normal = run_cmd(app)
    assert normal.returncode == 0 and b"desktop reached" in normal.stdout
    settings = app / ".fusion-dev"
    settings.mkdir()
    external = tmp_path / "existing & notes"
    (settings / "workspace.txt").write_text(str(external), encoding="ascii")
    missing_workspace = run_cmd(app)
    assert missing_workspace.returncode == 1 and b"workspace unavailable" in missing_workspace.stdout
    assert not external.exists()
    (external / ".fusion-workbench").mkdir(parents=True)
    entry.write_text(
        "import sys, pathlib\n"
        "assert pathlib.Path(sys.argv[2]) == pathlib.Path(__file__).parents[2] / 'existing & notes'\n"
        "print('configured workspace')\n",
        encoding="ascii",
    )
    explicit = run_cmd(app)
    assert explicit.returncode == 0 and b"configured workspace" in explicit.stdout
    entry.write_text("raise SystemExit(20)", encoding="ascii")
    duplicate = run_cmd(app)
    assert duplicate.returncode == 20 and b"already open" in duplicate.stdout
