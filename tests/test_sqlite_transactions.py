"""事务只影响测试库，不使用本机工作区。"""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing

import pytest
from vivian_agent.infrastructure.storage import DB, SQLiteRepository


def test_sqlite_isolation_and_nested_rollback(tmp_path):
    db = SQLiteRepository(tmp_path, create=True)
    db.write("a.json", b"1")
    with ThreadPoolExecutor(1) as workers, db.transaction():
        db.write("a.json", b"2")
        assert workers.submit(db.read, "a.json").result() == b"1"
        with pytest.raises(ValueError):
            db.import_rows({"b.json": b"3", "bad.json": b"{"})
        with pytest.raises(ValueError):
            db.backup(tmp_path / "busy")
        assert db.keys() == ["a.json"]
        assert db.read("a.json") == b"2"
    with pytest.raises(RuntimeError), db.transaction():
        db.delete("a.json")
        db.write("dir/b.json", b"4")
        assert db.children("dir") == ["dir/b.json"]
        raise RuntimeError("simulated interruption")
    assert SQLiteRepository(tmp_path).snapshot() == {"a.json": b"2"}


@pytest.mark.parametrize("table", ["workspace_meta", "schema_migrations"])
def test_sqlite_unknown_version_refused(tmp_path, table):
    db = SQLiteRepository(tmp_path, create=True)
    with closing(db.connect()) as conn, conn:
        conn.execute(f"UPDATE {table} SET version=999")
    raw = (tmp_path / DB).read_bytes()
    with pytest.raises(ValueError, match="unsupported schema"):
        SQLiteRepository(tmp_path)
    assert (tmp_path / DB).read_bytes() == raw


def test_sqlite_missing_never_recreated(tmp_path):
    db = SQLiteRepository(tmp_path, create=True)
    db.path.unlink()
    with pytest.raises(FileNotFoundError):
        db.write("a.json", b"1")
    assert not db.path.exists()
