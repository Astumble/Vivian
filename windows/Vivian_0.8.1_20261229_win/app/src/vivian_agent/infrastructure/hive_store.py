"""本机协作日志。按工作区按需建表，命令回执和事件共享同一条 SQLite 记录。"""
from contextlib import closing, contextmanager
import json
from pathlib import Path
import sqlite3
from typing import Iterator
from threading import RLock

from vivian_agent.infrastructure.storage import safe

HIVE = "hive.sqlite3"
# SQLite 提交会删除临时 journal。检查路径至关闭连接之间，同库线程不能并发重建它。
_locks = tuple(RLock() for _ in range(32))


def path_for(root: Path) -> Path:
    """拒绝主文件和辅助文件的链接与目录穿越。"""
    for suffix in ("", "-journal", "-wal", "-shm"):
        path = safe(root, HIVE + suffix)
        if path.exists() and (not path.is_file() or path.stat().st_nlink != 1):
            raise ValueError("INVALID_ARGUMENT")
    return root / HIVE


@contextmanager
def transaction(root: Path) -> Iterator[sqlite3.Connection]:
    """单机写入短事务只分配日志序号，不持有跨任务锁。"""
    with _locks[hash(root) % len(_locks)], closing(sqlite3.connect(path_for(root))) as db, db:
        db.execute("BEGIN IMMEDIATE")
        db.execute("CREATE TABLE IF NOT EXISTS hive_events("
                   "room TEXT, seq INTEGER, id TEXT UNIQUE, event TEXT NOT NULL, PRIMARY KEY(room,seq))")
        yield db


def rooms(root: Path) -> list[dict]:
    """空白工作区只读访问不落盘。列表不返回完整事件与凭据。"""
    with _locks[hash(root) % len(_locks)]:
        return _rooms(root)


def _rooms(root: Path) -> list[dict]:
    path = path_for(root)
    if not path.exists():
        return []
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
        rows = db.execute("SELECT room, json_extract(event,'$.data.goal') FROM hive_events "
                          "WHERE seq=1 AND coalesce(json_extract(event,'$.data.demo'),0)=0 ORDER BY rowid DESC")
        return [dict(id=r, goal=g) for r, g in rows]


def read_events(root: Path, room: str) -> list[dict]:
    """预检仅重放现有事件，不创建房间或推进邀请计时。"""
    with _locks[hash(root) % len(_locks)]:
        path = path_for(root)
        if not path.exists():
            return []
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
            return events(db, room)


def events(db: sqlite3.Connection, room: str) -> list[dict]:
    """按房间隔离读取。"""
    rows = db.execute("SELECT event FROM hive_events WHERE room=? ORDER BY seq", (room,))
    return [json.loads(row[0]) for row in rows]


def append(db: sqlite3.Connection, room: str, event: dict) -> None:
    """不存在更新与删除原始消息的方法。"""
    raw = json.dumps(event, ensure_ascii=False, allow_nan=False)
    db.execute("INSERT INTO hive_events VALUES(?,?,?,?)", (room, event["seq"], event["id"], raw))
