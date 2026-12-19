"""通过同一组离线契约核对三种仓库。"""
import pytest
from vivian_agent.infrastructure.storage import JsonRepository, MemoryRepository, SQLiteRepository


@pytest.mark.parametrize("kind", ["json", "sqlite", "memory"])
def test_repository(tmp_path, kind):
    """验证读写、覆盖、拒绝越界和缺失行为。"""
    repo = {"json": lambda: JsonRepository(tmp_path), "memory": MemoryRepository,
            "sqlite": lambda: SQLiteRepository(tmp_path, create=True)}[kind]()
    for value in (b"{}", b'{"x":1}'):
        repo.write("node.json", value)
        assert repo.read("node.json") == value
    assert repo.keys() == ["node.json"]
    with pytest.raises(ValueError):
        repo.read("../other.json")
    with pytest.raises(KeyError):
        repo.read("missing.json")


@pytest.mark.parametrize("kind", ["json", "sqlite", "memory"])
def test_record_contract(tmp_path, kind):
    from vivian_agent.workbench.records import Records
    repo = {"json": lambda: JsonRepository(tmp_path), "memory": MemoryRepository,
            "sqlite": lambda: SQLiteRepository(tmp_path, create=True)}[kind]()
    records = Records(tmp_path, repo)
    folder = tmp_path / "zones"
    zone = folder / "sample.json"
    assert not records.exists(zone)
    with pytest.raises(FileNotFoundError):
        records.read(zone)
    records.write(zone, {"name": "区域", "extra": 1})
    records.write(folder / "sub/item.json", [])
    records.write(tmp_path / "other/item.json", [])
    assert records.read(zone)["extra"] == 1
    assert records.children(folder) == [zone]
    records.remove(zone)
    records.remove(zone)
    assert not records.exists(zone)
    assert len(repo.keys()) == 2
    for action in (repo.children, repo.delete):
        with pytest.raises(ValueError):
            action("../outside")
    with pytest.raises(ValueError):
        records.write(tmp_path / "task.md", {})
