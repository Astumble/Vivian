"""桌面和开发服务在临时工作区内启动、失败及退出。"""
import json
import os
from pathlib import Path
import sys
from types import SimpleNamespace
from urllib.request import Request, urlopen
import pytest

from vivian_agent import config, runtime_host
from vivian_agent.ui import shell


def test_serve_releases_own_host(monkeypatch, tmp_path):
    stopped = []
    monkeypatch.setenv("FUSION_WORKSPACE", str(tmp_path))
    monkeypatch.setattr(shell, "_already_running", lambda port: False)
    monkeypatch.setattr(shell, "_ensure_host", lambda root, wait: root)
    monkeypatch.setattr(shell, "_stop_host", stopped.append)
    monkeypatch.setattr(shell, "_launch_window", lambda *args, **kwargs: SimpleNamespace(wait=lambda: 0))
    assert shell.serve(browser=True, port=0) == 0
    assert stopped == [tmp_path]


def test_desktop_loopback_and_exit(monkeypatch, tmp_path):
    from native_app import commercial

    owners = []

    def probe(room):
        owners.append(room)
        assert not room.closed and room.port is None
        url = config.SERVICE_URL + "/api/notes"
        headers = {"X-Fusion-Session": os.environ["FUSION_DESKTOP_SESSION"]}
        with urlopen(Request(url, headers=headers), timeout=5) as response:
            assert json.load(response)["ok"]
        plugins = Request(config.SERVICE_URL + "/desktop/plugins", data=b'{"action":"list"}', headers=headers)
        plugins.add_header("Content-Type", "application/json")
        with urlopen(plugins, timeout=5) as response:
            assert json.load(response)["items"][0]["id"] == "live2d"
        return 0

    for key in ("M9_SERVICE_PORT", "FUSION_WORKSPACE", "FUSION_DESKTOP_SESSION", "FUSION_RESTART_COMPAT",
                "RAVEN_HOME", "QTWEBENGINE_CHROMIUM_FLAGS", "M9_QT_FALLBACK"):
        monkeypatch.setenv(key, "")
        monkeypatch.delenv(key)
    monkeypatch.setattr(config, "DEFAULT_PORT", config.DEFAULT_PORT)
    monkeypatch.setattr(config, "SERVICE_URL", config.SERVICE_URL)
    monkeypatch.setattr(sys, "argv", ["demo", "--workspace", str(tmp_path), "--compat"])
    monkeypatch.setitem(sys.modules, "native_app.main", SimpleNamespace(main=probe))
    monkeypatch.setattr(commercial, "minimal_adapters", lambda root: {})
    assert commercial.run() == 0
    assert owners[0].closed and owners[0].motion.stopping.is_set()
    assert not (tmp_path / config.DESKTOP_LOCK).exists()


@pytest.mark.parametrize("partial", [True, False])
def test_candidate_cleanup(tmp_path, monkeypatch, partial):
    version = tmp_path / "version.json"
    version.write_text("{}")
    host = SimpleNamespace(home_config=version, merged_dir=tmp_path, ec_config={})
    monkeypatch.setattr(runtime_host, "merge_config", lambda *args: {})
    monkeypatch.setattr(runtime_host, "build_generation", lambda *a, **kw: "test")
    if partial:
        def fail_write(path, *args, **kwargs):
            path.touch()
            raise OSError("simulated disk full")

        monkeypatch.setattr(Path, "write_text", fail_write)
        with pytest.raises(OSError):
            runtime_host.RuntimeHost._build_candidate(host, "test", version)
    else:
        assert runtime_host.RuntimeHost._build_candidate(host, "test", version) == "test"
    assert not list(tmp_path.glob("merged-*.json"))
