"""数据层实现，供离线迁移与仓库契约测试使用。"""
import json
import sqlite3
import uuid
from contextlib import closing, contextmanager
from pathlib import Path, PurePosixPath
from threading import RLock, local
from vivian_agent.shared.atomic_io import write_text_atomic

DB = "workspace.sqlite3"
VERSION = 1


def relative(key: str) -> str:
    """不接受盘符、路径穿越、NTFS 数据流或非规范名称。"""
    p = PurePosixPath(key)
    if not p.parts or p.is_absolute() or "\\" in key or ":" in key or ".." in p.parts or p.as_posix() != key:
        raise ValueError("invalid relative key")
    return key


def safe(root: Path, key: str) -> Path:
    """校验链接和目录联接，调用方只传工作区内路径。"""
    target = root / relative(key)
    if target.resolve() != target or not target.resolve().is_relative_to(root):
        raise ValueError("linked path")
    return target


class MemoryRepository:
    """测试使用内存记录，无外部副作用。"""

    def __init__(self) -> None:
        """创建独立记录集合。"""
        self.rows: dict[str, bytes] = {}

    def read(self, key: str) -> bytes:
        """缺失键统一抛出 KeyError。"""
        return self.rows[relative(key)]

    def write(self, key: str, raw: bytes) -> None:
        """保存不可变的原始 JSON 字节。"""
        self.rows[relative(key)] = raw

    def keys(self) -> list[str]:
        """按路径稳定排序。"""
        return sorted(self.rows)


    def delete(self, key: str) -> None:
        self.rows.pop(relative(key), None)

    def children(self, folder: str) -> list[str]:
        return direct_children(self.keys(), folder)


def direct_children(keys: list[str], folder: str) -> list[str]:
    parent = relative(folder)
    return sorted(k for k in keys if k.endswith(".json") and k.rpartition("/")[0] == parent)


class JsonRepository:
    """旧项目按文件名访问 JSON，只在指定目录保存。"""

    def __init__(self, root: Path) -> None:
        """确定兼容根目录。"""
        self.root = root.resolve()

    def read(self, key: str) -> bytes:
        """保留原始编码及换行。"""
        try:
            return safe(self.root, key).read_bytes()
        except FileNotFoundError as error:
            raise KeyError(key) from error

    def write(self, key: str, raw: bytes) -> None:
        """旧版业务通过已有原子写接口更新记录。"""
        path = safe(self.root, key)
        path.parent.mkdir(parents=True, exist_ok=True)
        write_text_atomic(path, raw.decode("utf8"))

    def keys(self) -> list[str]:
        """列出结构化文件。"""
        return sorted(p.relative_to(self.root).as_posix() for p in self.root.rglob("*.json"))


    def delete(self, key: str) -> None:
        safe(self.root, key).unlink(missing_ok=True)

    def children(self, folder: str) -> list[str]:
        directory = safe(self.root, folder)
        return sorted(item.relative_to(self.root).as_posix() for item in directory.glob("*.json")
                      if item.is_file() and not item.is_symlink())


class SQLiteRepository:
    """版本一以路径为键保留未知字段与原始字节。每次操作独占短连接。"""

    def __init__(self, root: Path, *, create: bool = False) -> None:
        """只在显式新建时初始化，不自动升级已有数据库。"""
        self.path = safe(root.resolve(), DB)
        self.lock = RLock()
        self._local = local()
        if create:
            self.path.touch(exist_ok=False)
        if not self.path.is_file():
            raise FileNotFoundError(self.path)
        with self.transaction() as conn:
            if create:
                conn.execute("CREATE TABLE workspace_meta(id TEXT PRIMARY KEY, version INTEGER)")
                conn.execute("INSERT INTO workspace_meta VALUES (?,?)", (uuid.uuid4().hex, VERSION))
                conn.execute("CREATE TABLE records(path TEXT PRIMARY KEY, raw BLOB NOT NULL)")
                conn.execute("CREATE TABLE schema_migrations(version INTEGER PRIMARY KEY)")
                conn.execute("INSERT INTO schema_migrations VALUES (?)", (VERSION,))
            if (conn.execute("SELECT version FROM workspace_meta").fetchall() != [(VERSION,)]
                    or conn.execute("SELECT version FROM schema_migrations ORDER BY version").fetchall()
                    != [(VERSION,)]):
                raise ValueError("unsupported schema")
            conn.execute("SELECT path, raw FROM records LIMIT 0")
            if conn.execute("PRAGMA quick_check").fetchall() != [("ok",)]:
                raise ValueError("damaged workspace database")

    @contextmanager
    def transaction(self):
        """只在发起写入的线程中共享连接。内层操作失败可单独回滚。"""
        with self.lock:
            current = getattr(self._local, "db", None)
            if current is not None:
                current.execute("SAVEPOINT nested")
                try:
                    yield current
                except BaseException:
                    current.execute("ROLLBACK TO nested")
                    raise
                finally:
                    current.execute("RELEASE nested")
                return
            with closing(self.connect()) as conn, conn:
                conn.execute("BEGIN IMMEDIATE")
                self._local.db = conn
                try:
                    yield conn
                finally:
                    del self._local.db

    @contextmanager
    def _reader(self):
        current = getattr(self._local, "db", None)
        if current is not None:
            yield current
        else:
            with closing(self.connect()) as session:
                yield session

    def snapshot(self) -> dict[str, bytes]:
        """在同一条查询的读快照内取出全部结构化记录。"""
        with self._reader() as conn:
            return dict(conn.execute("SELECT path,raw FROM records ORDER BY path"))


    def connect(self) -> sqlite3.Connection:
        """保持 DELETE 模式，连接不跨线程共享。"""
        if self.path.is_symlink() or self.path.stat().st_nlink != 1:
            raise ValueError("linked database")
        conn = sqlite3.connect(self.path.as_uri() + "?mode=rw", uri=True, timeout=3)
        conn.execute("PRAGMA foreign_keys=ON")
        if conn.execute("PRAGMA journal_mode").fetchone()[0] != "delete":
            conn.close()
            raise ValueError("unexpected journal mode")
        return conn

    def read(self, key: str) -> bytes:
        """读取记录，缺失时拒绝编造默认值。"""
        with self._reader() as conn:
            item = conn.execute("SELECT raw FROM records WHERE path=?", (relative(key),)).fetchone()
            if not item:
                raise KeyError(key)
            return item[0]

    def write(self, key: str, raw: bytes) -> None:
        """事务写入一条记录。"""
        self.import_rows({key: raw})

    def import_rows(self, rows: dict[str, bytes]) -> None:
        """只要有无效 JSON 就整批撤销。"""
        with self.transaction() as conn:
            for key, content in rows.items():
                json.loads(content)
                conn.execute("INSERT OR REPLACE INTO records VALUES (?,?)", (relative(key), content))

    def keys(self) -> list[str]:
        """始终返回确定顺序。"""
        with self._reader() as conn:
            return [r[0] for r in conn.execute("SELECT path FROM records ORDER BY path")]

    def backup(self, target: Path) -> None:
        """只备份数据库，Markdown 随独立工作区副本校验。"""
        if getattr(self._local, "db", None) is not None:
            raise ValueError("cannot back up an open transaction")
        target.touch(exist_ok=False)
        with self.lock, closing(self.connect()) as conn, closing(sqlite3.connect(target)) as other:
            conn.backup(other)
            if other.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
                raise ValueError("backup integrity")

    def delete(self, key: str) -> None:
        with self.transaction() as conn:
            conn.execute("DELETE FROM records WHERE path=?", (relative(key),))

    def children(self, folder: str) -> list[str]:
        prefix = relative(folder) + "/"
        with self._reader() as conn:
            rows = conn.execute("SELECT path FROM records WHERE substr(path,1,?)=?", (len(prefix), prefix))
            return direct_children([row[0] for row in rows], folder)
