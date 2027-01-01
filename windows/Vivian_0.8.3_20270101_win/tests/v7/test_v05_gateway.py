"""Exercise host assembly through the public Memory and workbench APIs."""
from pathlib import Path

import pytest


def test_memory_host_registration_and_fallback(tmp_path, monkeypatch):
    from vivian_agent.application.memory import Memory
    from vivian_agent.application.memory_v7 import Registry, MEMORY, ENCODER
    from vivian_agent.extensions.agents.vivian import memory_for, project_id
    root = tmp_path / "项目"
    root.mkdir()
    other = tmp_path / "beta"
    other.mkdir()
    monkeypatch.setenv("VIVIAN_SHARED_PROJECTS", str(other))
    monkeypatch.delenv("VIVIAN_LEARNING_PROJECTS", raising=False)
    calls = []
    def build(ctx):
        calls.append(ctx.scope.project_id)
        return Memory(ctx.database, ctx.scope.project_id, shared=ctx.scope.readable,
                      writable=ctx.scope.writable)
    registry = Registry()
    registry.register(MEMORY, build)
    with pytest.raises(ValueError):
        registry.register(MEMORY, build)
    with pytest.raises(ValueError):
        registry.register(ENCODER, build, requires=(ENCODER,))
    registry.freeze()
    with pytest.raises(RuntimeError):
        registry.register(ENCODER, build)
    m = memory_for(tmp_path / "home", root, registry=registry)
    m.record("one","语音输入","本地")
    assert calls == [project_id(root)]
    assert m.search("语音")[0]["id"] == "one"
    assert project_id(other) in m.projects and project_id(other) not in m.writable
    assert m.engine == "sparse"
 
def test_v7_catalog_and_host_paths(tmp_path, monkeypatch):
    import vivian
    from vivian_agent import __version__
    from vivian_agent.extensions.agents.vivian import memory_home, memory_for
    from vivian_agent.workbench.api import WorkbenchService
    monkeypatch.delenv("VIVIAN_HOME", raising=False)
    assert memory_home() == (Path.home() / ".vivian-7").resolve()
    monkeypatch.setenv("VIVIAN_HOME", str(tmp_path / "data"))
    root = tmp_path / "workspace"
    wb = WorkbenchService(root)
    db = memory_for(memory_home(), root)
    details = vivian.dispatch(wb, db, {"op":"catalog"})
    assert details["version"] == __version__ == "0.8.3"
    assert details["memory_contract"] == "1" and details["modules"] == ["memory.v1"]
    assert details["memory_engine"] == "sparse"
    db.record("t","音画同步","clock")
    rows = vivian.dispatch(wb, db, {"op":"search","query":"音画同步","project":"bogus"})
    assert rows[0]["id"] == "t"
    with pytest.raises(ValueError):
        vivian.dispatch(wb, db, {"op":"activate","engine":"unknown","report":db.experiment()["id"],"confirm":True})
    assert db.engine == "sparse"
