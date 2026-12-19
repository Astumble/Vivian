"""用临时发布目录验证版本边界，不读取本机用户项目。"""
import importlib.util
from pathlib import Path
import sys

import pytest


def load_script(name):
    """加载工具脚本后恢复搜索路径。"""
    path = Path(__file__).resolve().parents[1] / "scripts" / (name + ".py")
    spec = importlib.util.spec_from_file_location("local_release_tool", path)
    module = importlib.util.module_from_spec(spec)
    paths = sys.path[:]
    try:
        spec.loader.exec_module(module)
    finally:
        sys.path[:] = paths
    return module


def test_version_folder(tmp_path, monkeypatch):
    """旧版只读，选择数字版本最大的前序版本，源码随新包走。"""
    kit = load_script("release-kit")
    verify = load_script("verify-snapshot")
    kit.ROOT = tmp_path
    kit.PRODUCT = "M13.24"
    assert kit.previous_release() is None
    for version in ("13.9", "13.22", "13.23", "14.01"):
        old = tmp_path / f"VivianAgent-M{version}_2026-12-12"
        (old / "VivianAgent").mkdir(parents=True)
        (old / "VivianAgent/VivianAgent.exe").touch()
    stage = tmp_path / "VivianAgent-M13.24_2026-12-13"
    (stage / "VivianAgent").mkdir(parents=True)
    (stage / "VivianAgent/VivianAgent.exe").touch()
    kit.prepare(stage, "2026-12-13")
    assert not list((stage / "Workspace").iterdir())
    assert [f.name for f in stage.glob("Open *.cmd")] == ["Open M13.23 Workspace.cmd"]
    assert "VivianAgent-M13.23_2026-12-12" in (stage / "Open M13.23 Workspace.cmd").read_text("ascii")
    source = tmp_path / "example.py"
    source.write_text("print(1)")
    monkeypatch.setattr(kit, "sources", lambda: {"example.py": kit.hash_file(source)})
    kit.seal(stage, "2026-12-13")
    assert not (tmp_path / "dist").exists()
    target = tmp_path / "restored"
    verify.check(stage, target)
    assert (target / "example.py").read_text() == "print(1)"
    with pytest.raises(FileExistsError):
        kit.seal(stage, "2026-12-13")
    archive = next((stage / "dist/handoff").glob("*.zip"))
    archive.write_bytes(b"damaged fixture")
    with pytest.raises(ValueError, match="archive mismatch"):
        verify.check(stage, None)


def test_staged_release(tmp_path):
    kit = load_script("release-kit")
    kit.ROOT = tmp_path
    kit.PRODUCT = "M13.23"
    prev = tmp_path / "VivianAgent-M13.22_2026-12-12"
    (prev / "VivianAgent").mkdir(parents=True)
    (prev / "VivianAgent/VivianAgent.exe").touch()
    data = tmp_path / "UserData/M13.20/Workspace/.fusion-workbench"
    data.mkdir(parents=True)
    stage = tmp_path / ".handoff-tmp/build-qa/VivianAgent-M13.23_2026-12-14"
    stage.mkdir(parents=True)
    with pytest.raises(ValueError):
        kit.prepare(prev, "2026-12-14", staged=True)
    kit.prepare(stage, "2026-12-14", staged=True)
    for version, root in (("M13.20", data.parents[1]), ("M13.22", prev)):
        text = (stage / f"Open {version} Workspace.cmd").read_text("ascii")
        rel = text.split("%~dp0", 1)[1].split('"', 1)[0]
        assert (stage / rel).resolve() == root / "Workspace"
    assert not list(data.iterdir())
