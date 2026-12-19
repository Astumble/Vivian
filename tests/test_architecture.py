"""独立小型包测试架构门禁，不加载工作区。"""
from pathlib import Path
import runpy
import pytest


@pytest.fixture
def rules(monkeypatch):
    root = Path(__file__).resolve().parents[1] / "scripts"
    monkeypatch.syspath_prepend(str(root))
    return runpy.run_path(str(root / "check-architecture.py"))


def test_cycle_with_relative_and_delayed_imports(rules, tmp_path):
    a, b = tmp_path / "a.py", tmp_path / "b.py"
    a.write_text("from . import b\n")
    b.write_text("def call():\n    from pkg.a import run\n")
    modules = {"pkg.a": a, "pkg.b": b}
    edges = rules["dependencies"](modules)
    assert list(rules["cycles"](edges)) == ["pkg.a -> pkg.b -> pkg.a"]
    b.write_text("if typing.TYPE_CHECKING:\n    import pkg.a\n")
    assert not list(rules["cycles"](rules["dependencies"](modules)))
    b.write_text("import pkg.b\n")
    assert list(rules["cycles"](rules["dependencies"](modules))) == ["pkg.b -> pkg.b"]


def test_limits_and_layers(rules, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    p = Path("src/vivian_agent/application/tasks.py")
    p.parent.mkdir(parents=True)
    p.write_text("async def run():\n" + "    pass\n" * 59)
    assert not list(rules["violations"](p))
    p.write_text("async def run():\n" + "    pass\n" * 60 + "from .. import infrastructure\n")
    issues = list(rules["violations"](p))
    assert any("oversized run" in s for s in issues)
    assert any("vivian_agent.infrastructure" in s for s in issues)
    p.write_text("pass\n" * 401)
    assert any("exceeds 400" in s for s in rules["violations"](p))
