"""Synthetic data only. Exercise the scanner on the staged bytes without touching this repository."""
from collections import Counter
from io import BytesIO
import subprocess

import pytest
from scripts import privacy


@pytest.mark.parametrize("name", [
    "a/.env.local", "a/SecretS.json", "tmp/.fusion-workbench/nodes/m.md",
    "VivianAgent-M13.22_2026-12-12/build.json", "UserData/x", "a/key.pfx",
    "cache/a.sqlite3-wal", "a/agent_workspaces/x", "dir/.git/config",
])
def test_privacy_paths(name):
    assert privacy.private(name)
    assert not privacy.private("src/example.py")
    assert not privacy.private(".env.example")


def test_privacy_content(monkeypatch):
    monkeypatch.setattr(privacy, "BLOCK", 128)
    for start in [b"sk-", b"ghp_", b"Bearer ", b"API_KEY = '", b'"access_token": "']:
        data = b"." * 127 + start + b"z" * 35
        assert "credential-pattern" in privacy.scan(BytesIO(data), len(data))
    raw = ("C:" + "/Users/" + "synthetic/project").encode("utf-16-le")
    assert privacy.scan(BytesIO(raw), len(raw)) == {"user-path"}
    assert not privacy.scan(BytesIO(b"Hello"), 5)
    with pytest.raises(ValueError):
        privacy.scan(BytesIO(b"short"), 10)


def test_privacy_index(tmp_path, capsys):
    def git(*args):
        subprocess.run(["git", "-C", str(tmp_path), *args], check=True, capture_output=True)

    git("init", "--quiet")
    data = "sk-" + "x" * 30
    path = tmp_path / "example.md"
    path.write_text(data)
    git("add", "example.md")
    path.write_text("clean")
    totals = privacy.audit(tmp_path, staged=True)
    assert totals["credential-pattern"] == 1
    assert data not in capsys.readouterr().out
    git("add", "example.md")
    assert privacy.audit(tmp_path, staged=True) == Counter(paths=1, blob=1)


def test_privacy_qml():
    data = b"flag ? TextInput.Password : TextInput.NormalMode"
    assert not privacy.scan(BytesIO(data), len(data))
    data += b" password=" + b"q" * 32
    assert "credential-pattern" in privacy.scan(BytesIO(data), len(data))
