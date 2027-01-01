from pathlib import Path
import re

from vivian_agent.workbench.api import WorkbenchService

APP = Path(__file__).resolve().parents[2] / "app"


def test_desktop_harness_and_assets(tmp_path):
    from native_app.clients import install
    from native_app.commercial import _desktop_handler

    wb = WorkbenchService(tmp_path / "work")
    install(wb)
    agents = wb.turns.catalog()
    assert agents[0]["id"] == "vivian" and "DeepSeek Harness" in agents[0]["label"]
    assert callable(_desktop_handler)
    assert not any(a["id"].startswith("minimal") for a in wb.list_notes()["agents"])
    assert not list((APP / "native_app").glob("minimal*.py"))
    ui = APP / "src/vivian_agent/ui"
    assert 'value="vivian" selected' in (ui / "index.html").read_text("utf8")
    for f in (ui / "app").glob("*.js"):
        script = f.read_text("utf8")
        assert "minimal" not in script.lower()
        for module in re.findall(r'["\'](\./[^"\']+\.js)["\']', script):
            assert (f.parent / module).exists(), module


def test_native_turn_indexes_real_bge_and_uses_harness(tmp_path, monkeypatch):
    import json
    from test_commands_runtime import _Completion, _ModelServer
    from test_workbench import configure, run_turn
    from native_app.clients import install
    from vivian_agent.extensions.agents.vivian import memory_for
    from vivian_agent.application.memory_v7.semantic import LocalBGE, semantic_registry

    registry = semantic_registry(LocalBGE(APP.parent / "models/bge-small-zh-v1.5"))
    root = tmp_path / "project"
    with _ModelServer([_Completion("首字延迟约两秒。"), _Completion("约两秒")]) as model:
        configure(monkeypatch, tmp_path, model)
        wb = WorkbenchService(root, memory_registry=registry)
        install(wb)
        first, _ = run_turn(wb, "项目测试")
        assert first["status"] == "completed"
        store = memory_for(tmp_path / "data", root, registry=registry)
        assert store.vector_info(first["turn_id"])["dimension"] == 512
        second, _ = run_turn(wb, "等多久开始冒字")
        assert second["memory"]["presented"] == [first["turn_id"]]
        assert second["memory"]["personal_dimension"] == 128
        assert first["turn_id"] in json.dumps(model.captured()[1]["messages"])


def test_desktop_memory_lookup_and_pair_are_local_and_scoped(tmp_path, monkeypatch):
    import pytest
    from native_app.local_memory import MemoryPanel
    from vivian_agent.application.memory_v7.semantic import LocalBGE, semantic_registry
    from vivian_agent.extensions.agents.vivian import memory_for
    home = tmp_path / "storage"
    monkeypatch.setenv("VIVIAN_HOME", str(home))
    wb = WorkbenchService(tmp_path / "desk", memory_registry=semantic_registry(
        LocalBGE(APP.parent / "models/bge-small-zh-v1.5")))
    m = memory_for(home, wb.workspace, registry=wb.memory_registry)
    m.record("a", "首字延迟", "首字延迟约两秒。")
    m.record("b", "显示样式", "字体为蓝色")
    m.record("secret", "仅限本地", "私有文本", privacy=3)
    m.record("x", "对比", "已完成", presented=[dict(id=k, version=0) for k in ("a","b","secret")], note="n")
    panel = MemoryPanel(wb)
    data = panel.request(dict(action="search", query="等多久开始冒字"))
    assert data["hits"][0]["id"] == "a"
    assert data["trace"]["personal_dimension"] == 128
    view = dict(note="n", anchor="x", action="sources")
    assert {r["id"] for r in panel.request(view)["items"]} == {"a","b"}
    pair = dict(view, action="compare", positive="a", negative="b", confirm=True)
    for wrong in [dict(pair, note="other"), dict(pair, negative="secret"), dict(pair, confirm=False)]:
        with pytest.raises(PermissionError):
            panel.request(wrong)
    response = panel.request(pair)
    assert m.evidence.replay("x") == {"a": 1., "b": -1.}
    panel.request(dict(view, action="retract", event=response["event"], confirm=True))
    assert not m.evidence.replay("x")
