"""工作区迁移的敏感配置、残留状态及一致性保护。"""
import pytest
from vivian_agent.config import WORKBENCH_DIR
from vivian_agent.infrastructure.migration import convert
from vivian_agent.infrastructure.recovery import HISTORY
from vivian_agent.infrastructure.storage import SQLiteRepository
from vivian_agent.workbench.api import WorkbenchService


@pytest.fixture
def original(tmp_path):
    source = tmp_path / "old"
    service = WorkbenchService(source)
    service.create_note({"title": "sample"})
    service.turns.shutdown()
    return source


@pytest.mark.parametrize("name", ["private.json", ".raven-home/config.json", ".env", "private.key"])
def test_workspace_migration_private_files(original, tmp_path, name):
    path = original / name
    path.parent.mkdir(exist_ok=True)
    path.write_text('{"nested":{"apiKey":"fixture-only"}}', "utf8")
    with pytest.raises(ValueError):
        convert(original, tmp_path / "unsafe")
    assert not (tmp_path / "unsafe").exists()


def test_workspace_migration_pending_never_exports(original, tmp_path):
    source = convert(original, tmp_path / "converted")
    root = source / WORKBENCH_DIR
    (root / HISTORY / "pending").mkdir()
    with pytest.raises(ValueError, match="interrupted"):
        convert(source, tmp_path / "bad", export=True)
    assert not (tmp_path / "bad").exists()


def test_workspace_migration_bytes_and_rollback(original, tmp_path):
    body = next((original / WORKBENCH_DIR).glob("nodes/*/task.md"))
    raw = "  第一行\r\n# Markdown\n  α  ".encode()
    body.write_bytes(raw)
    project = convert(original, tmp_path / "converted")
    wb = WorkbenchService(project)
    wb.turns.shutdown()
    dest = convert(project, tmp_path / "export", export=True)
    assert (dest / body.relative_to(original)).read_bytes() == body.read_bytes() == raw
    body.unlink()
    with pytest.raises(ValueError, match="Markdown"):
        convert(original, tmp_path / "missing")


def test_workspace_migration_protect_backup(original, tmp_path):
    project = convert(original, tmp_path / "converted")
    root = project / WORKBENCH_DIR
    db = SQLiteRepository(root)
    db.write("config.json", b'{"access_token":"fixture-only"}')
    with pytest.raises(ValueError):
        WorkbenchService(project)
    assert not list((root / HISTORY).glob("*.zip"))
    with pytest.raises(ValueError, match="credential"):
        convert(project, tmp_path / "unsafe", export=True)
