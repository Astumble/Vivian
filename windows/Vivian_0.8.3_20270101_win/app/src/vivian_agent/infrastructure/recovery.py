"""工作台启动检查与受限快照。只在新目录中恢复，绝不覆盖故障现场。"""
import argparse
import hashlib
import json
import re
import sqlite3
import uuid
from contextlib import closing
from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED

from vivian_agent.config import WORKBENCH_DIR
from vivian_agent.infrastructure.graph_store import GRAPHS, database
from vivian_agent.infrastructure.hive_store import HIVE, path_for
from vivian_agent.infrastructure.migration import put, validate, validate_bodies
from vivian_agent.infrastructure.storage import DB, SQLiteRepository, safe

HISTORY = ".recovery"
TURNS = "turns.sqlite3"
LEDGER = "zones/ledger.jsonl"
BODY = re.compile(r"nodes/[a-z0-9][a-z0-9-]{2,63}/(task|log|context)\.md")
ARCHIVE = re.compile(r"startup-[0-9a-f]{64}\.zip")


def digest(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def allowed(key: str) -> bool:
    return key in (DB, TURNS, LEDGER, GRAPHS, HIVE) or BODY.fullmatch(key) is not None


def check_root(root: Path):
    if root.is_symlink() or root.is_junction():
        raise ValueError("linked workbench")
    for folder in ("nodes", "zones", "flows", "requests", HISTORY):
        path = safe(root, folder)
        if path.exists() and not path.is_dir():
            raise ValueError("invalid workspace directory")
    if (root / HISTORY / "pending").exists() or (root / HISTORY / "pending").is_symlink():
        raise ValueError("interrupted workbench write")
    for key in (DB, TURNS):
        for suffix in ("-wal", "-shm", "-journal"):
            if (root / (key + suffix)).exists():
                raise ValueError("pending database recovery")
    if any("area-backups" not in p.relative_to(root).parts for p in root.rglob("*.json")):
        raise ValueError("mixed JSON and SQLite records")


def checked_files(db: SQLiteRepository) -> dict[str, bytes]:
    root = db.path.parent
    check_root(root)
    rows = db.snapshot()
    validate(rows)
    expected = {k.split("/")[1] for k in rows if k.startswith("nodes/") and k.endswith("/meta.json")}
    validate_bodies(root, rows)
    keys = [DB]
    for key in (LEDGER, TURNS):
        if safe(root, key).exists():
            keys.append(key)
    for note in expected:
        keys.extend(f"nodes/{note}/{tab}.md" for tab in ("task", "context", "log"))
    files = {}
    for key in keys:
        path = safe(root, key)
        if not allowed(key) or not path.is_file() or path.stat().st_nlink != 1:
            raise ValueError("missing or linked workbench file")
        files[key] = path.read_bytes()
    if TURNS in files:
        with closing(sqlite3.connect((root / TURNS).as_uri() + "?mode=ro", uri=True)) as conn:
            if conn.execute("PRAGMA quick_check").fetchall() != [("ok",)]:
                raise ValueError("damaged turn store")
            conn.execute("SELECT id,replay,snapshot FROM turns LIMIT 0")
    # SQLite 备份会合并未刷回主文件的 WAL，不能直接复制运行日志的主文件。
    for store, check in ((database(root), "SELECT request, revision, snapshot FROM graph_runs LIMIT 0"),
                         (path_for(root), "SELECT room, seq, id, event FROM hive_events LIMIT 0")):
        if not store.exists():
            continue
        with closing(sqlite3.connect(store.as_uri() + "?mode=ro", uri=True)) as source:
            with closing(sqlite3.connect(":memory:")) as backup:
                source.backup(backup)
                if backup.execute("PRAGMA quick_check").fetchall() != [("ok",)]:
                    raise ValueError("damaged orchestration store")
                backup.execute(check)
                files[store.name] = backup.serialize()
    return files


def manifest(files: dict[str, bytes]) -> bytes:
    return json.dumps({k: digest(v) for k, v in files.items()}, sort_keys=True).encode()


def unpack(path: Path) -> dict[str, bytes]:
    if path.is_symlink() or not path.is_file() or path.stat().st_nlink != 1 or not ARCHIVE.fullmatch(path.name):
        raise ValueError("invalid recovery filename")
    with ZipFile(path) as z:
        names = z.namelist()
        if (len(set(names)) != len(names) or DB not in names or "manifest" not in names
                or any(not allowed(k) and k != "manifest" for k in names)):
            raise ValueError("invalid recovery contents")
        files = {k: z.read(k) for k in names if k != "manifest"}
        hashes = manifest(files)
        if z.read("manifest") != hashes or path.name != f"startup-{digest(hashes)}.zip":
            raise ValueError("recovery checksum mismatch")
        return files


def checkpoint(db: SQLiteRepository) -> Path:
    """启动写入前生成一致快照，重复内容不占新空间。"""
    history = safe(db.path.parent, HISTORY)
    with db.transaction():
        files = checked_files(db)
        hashes = manifest(files)
        history.mkdir(exist_ok=True)
        target = history / f"startup-{digest(hashes)}.zip"
        if target.exists():
            unpack(target)
            return target
        stage = history / f"{uuid.uuid4().hex}.partial"
        with ZipFile(stage, "x", ZIP_DEFLATED) as z:
            for key, raw in files.items():
                z.writestr(key, raw)
            z.writestr("manifest", hashes)
        with ZipFile(stage) as z:
            if z.testzip() or z.read("manifest") != hashes:
                raise ValueError("backup verification failed")
        stage.rename(target)
        unpack(target)
    old = [p for p in history.iterdir() if ARCHIVE.fullmatch(p.name) and p != target and not p.is_symlink()]
    for path in sorted(old, key=lambda p: p.stat().st_mtime_ns, reverse=True)[2:]:
        unpack(path)
        path.unlink()
    return target


def open_repository(root: Path, injected=None):
    """只有显式迁移产生的数据库采用 SQLite。禁止从丢失的库静默切回 JSON。"""
    path = root / DB
    history = root / HISTORY
    if not path.exists() and not path.is_symlink():
        if history.exists() or history.is_symlink():
            raise ValueError("工作区数据库缺失，请将备份恢复到新目录。")
        return injected
    if injected is not None:
        raise ValueError("cannot override workspace database")
    try:
        if root.is_symlink() or root.is_junction():
            raise ValueError("linked workbench")
        db = SQLiteRepository(root)
        checkpoint(db)
        return db
    except Exception as exc:
        raise ValueError("SQLite 工作区校验或备份失败，已停止打开。请检查版本、空间和备份。") from exc


def restore(source: Path, destination: Path) -> Path:
    """校验本机快照，分阶段恢复到工作区外的新项目。"""
    dst = destination.resolve()
    if (destination.is_symlink() or dst.exists() or dst.is_relative_to(source.resolve().parent)
            or any(p.name == WORKBENCH_DIR for p in dst.parents)
            or (source.parent.name == HISTORY and dst.is_relative_to(source.resolve().parents[2]))):
        raise ValueError("choose a separate new workspace")
    files = unpack(source)
    stage = dst.with_name(dst.name + ".partial-" + uuid.uuid4().hex)
    root = stage / WORKBENCH_DIR
    root.mkdir(parents=True)
    for key, raw in files.items():
        put(root, key, raw)
    if checked_files(SQLiteRepository(root)) != files:
        raise ValueError("restore verification failed")
    (root / HISTORY).mkdir()
    stage.rename(dst)
    return dst


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("destination", type=Path)
    args = parser.parse_args()
    print(restore(args.source, args.destination))
