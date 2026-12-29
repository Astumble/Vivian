"""将短工作台写操作放进 SQLite 事务。模型执行、外部工具不持有该事务。"""
import os
import shutil
from contextvars import ContextVar
from functools import wraps
from pathlib import Path

from vivian_agent.infrastructure.recovery import HISTORY
from vivian_agent.infrastructure.storage import SQLiteRepository, safe


class Rejected(Exception):
    """业务拒绝也必须让事务退出并回滚。"""


class FileChanges:
    """写前保留正文及账本原件。硬中断时保留 pending，禁止从混合状态启动。"""

    def __init__(self, root: Path):
        self.root = root
        self.pending = safe(root, HISTORY + "/pending")
        self.undo: dict[Path, Path | None] = {}
        self.active = False

    def track(self, path: Path, *, created=False, removing=False):
        key = path.relative_to(self.root).as_posix()
        safe(self.root, key)
        if path in self.undo or path.parent in self.undo:
            if removing:
                shutil.rmtree(path)
            return
        if not self.active:
            self.pending.mkdir(parents=True, exist_ok=False)
            self.active = True
        backup = self.pending / key
        if created:
            path.mkdir(exist_ok=False)
        if created or not path.exists():
            self.undo[path] = None
        else:
            backup.parent.mkdir(parents=True, exist_ok=True)
            if removing:
                path.rename(backup)
            else:
                shutil.copyfile(path, backup)
            self.undo[path] = backup

    def rollback(self):
        for path, backup in reversed(self.undo.items()):
            if backup is not None:
                os.replace(backup, path)
            elif path.is_dir():
                shutil.rmtree(path)
            else:
                path.unlink(missing_ok=True)
        self.finish()

    def finish(self):
        if self.active:
            shutil.rmtree(self.pending)


_current: ContextVar[FileChanges | None] = ContextVar("sqlite_changes", default=None)


def make_note_dir(path: Path):
    changes = _current.get()
    if changes is None:
        path.mkdir(exist_ok=False)
    else:
        changes.track(path, created=True)


def remember(path: Path):
    changes = _current.get()
    if changes is not None:
        changes.track(path)


def remove_note_dir(path: Path):
    changes = _current.get()
    if changes is None:
        shutil.rmtree(path)
    else:
        changes.track(path, removing=True)


def atomic_action(action):
    """统一按笔记锁、数据库锁顺序加锁。JSON 和内存实现沿用原执行路径。"""
    @wraps(action)
    def wrapped(wb, *args, **kwargs):
        repo = wb.records.repository
        if not isinstance(repo, SQLiteRepository) or _current.get() is not None:
            return action(wb, *args, **kwargs)
        with wb.notes.write_lock:
            changes = FileChanges(wb.root)
            if changes.pending.exists():
                raise ValueError("上次文件写入未完成，请先恢复独立副本。")
            token = _current.set(changes)
            try:
                with repo.transaction():
                    result = action(wb, *args, **kwargs)
                    if result.get("ok") is not True:
                        raise Rejected
            except Rejected:
                changes.rollback()
                return {k: v for k, v in result.items() if k != "note"}
            except BaseException:
                changes.rollback()
                raise
            else:
                changes.finish()
                return result
            finally:
                _current.reset(token)

    return wrapped
