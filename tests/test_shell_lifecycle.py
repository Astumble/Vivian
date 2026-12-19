"""复用已有开发服务时不可再次监听该端口或关闭旧宿主。"""
import pytest
from vivian_agent.ui import shell


@pytest.mark.parametrize("open_window", [True, False])
def test_existing_shell(monkeypatch, open_window):
    opened = []
    monkeypatch.setattr(shell, "_already_running", lambda port: True)
    monkeypatch.setattr(shell, "LocalService", lambda *_: pytest.fail("unexpected second service"))
    monkeypatch.setattr(shell, "_wait_for_window", lambda port, browser: opened.append(port) or 0)
    assert shell.serve(open_window=open_window, port=17001) == 0
    assert opened == ([17001] if open_window else [])
