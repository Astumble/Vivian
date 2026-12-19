"""
桌面外壳测试：数据根解析（E4）、环境变量固化、宿主命令选择。

所属层：测试（tests_ours）。

说明：
  不启动 Tk 主循环（CI/沙箱里没有交互桌面），只测纯函数部分。
"""

from __future__ import annotations

from pathlib import Path

from vivian_agent import desktop, desktop_runtime


def test_resolve_root_env_override(tmp_path: Path, monkeypatch) -> None:
    """VIVIAN_AGENT_HOME 优先（E4：路径不写死）。"""
    target = tmp_path / "portable"
    target.mkdir()
    monkeypatch.setenv("VIVIAN_AGENT_HOME", str(target))
    assert desktop_runtime.resolve_root() == target.resolve()


def test_prepare_env_sets_pythonpath_and_raven_home(tmp_path: Path, monkeypatch) -> None:
    """运行环境固化：PYTHONPATH 含工作区根；找到 raven home 就写 RAVEN_HOME。"""
    root = tmp_path / "app"
    home = root / "raven" / ".raven-home"
    home.mkdir(parents=True)
    (home / "config.json").write_text("{}", encoding="utf-8")
    monkeypatch.delenv("PYTHONPATH", raising=False)
    monkeypatch.delenv("RAVEN_HOME", raising=False)
    desktop_runtime.prepare_env(root)
    import os

    assert str(root) in os.environ["PYTHONPATH"]
    assert os.environ["RAVEN_HOME"] == str(home)


def test_host_command_prefers_sibling_host_exe(tmp_path: Path, monkeypatch) -> None:
    """打包后：优先用 dist/VivianAgentHost/VivianAgentHost.exe 作为宿主。"""
    app_dir = tmp_path / "dist" / "VivianAgent"
    app_dir.mkdir(parents=True)
    host_dir = tmp_path / "dist" / "VivianAgentHost"
    host_dir.mkdir()
    host_exe = host_dir / "VivianAgentHost.exe"
    host_exe.write_bytes(b"MZ")
    monkeypatch.setattr(desktop.sys, "frozen", True, raising=False)
    monkeypatch.setattr(desktop.sys, "executable", str(app_dir / "VivianAgent.exe"), raising=False)
    app = desktop._Desktop(port=18700, host_port=18893, open_browser=False, smoke_seconds=None, topmost=False)
    command = app._host_command()
    assert command is not None
    assert command[0] == str(host_exe)