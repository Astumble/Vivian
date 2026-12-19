"""工作区内持久化回合快照。数据库按需创建，使用旧项目时不触发格式升级。"""
import json
import logging
import sqlite3
from contextlib import closing
from threading import RLock

from vivian_agent.infrastructure.storage import safe


class TurnStore:
    """一条记录包含幂等键、任务编号和恢复用终态。"""

    def __init__(self, root):
        """启动时仅保存路径，首次写入前不创建文件。"""
        self.path = safe(root, "turns.sqlite3")
        self.lock = RLock()

    def lookup(self, key, *, replay=False):
        """按专用列查找，未完成的历史任务禁止自动重试。"""
        if not self.path.exists():
            return None
        field = "replay" if replay else "id"
        with self.lock, closing(sqlite3.connect(self.path)) as db:
            row = db.execute(f"SELECT snapshot FROM turns WHERE {field}=?", (key,)).fetchone()
            return json.loads(row[0]) if row else None

    def latest_id(self, note_id: str) -> str | None:
        """按创建顺序取本笔记最新回合，兼容原版本的三列任务表。"""
        if not self.path.exists():
            return None
        with self.lock, closing(sqlite3.connect(self.path)) as db:
            row = db.execute("SELECT id FROM turns WHERE json_extract(snapshot,'$.note_id')=? "
                             "ORDER BY rowid DESC LIMIT 1", (note_id,)).fetchone()
            return row[0] if row else None

    def recover_interrupted(self) -> int:
        """仅由持有桌面锁的启动入口调用。保留原幂等键及审批记录，绝不重放。"""
        if not self.path.exists():
            return 0
        uri = self.path.resolve().as_uri() + "?mode=rw"
        try:
            with self.lock, closing(sqlite3.connect(uri, uri=True, timeout=1)) as db, db:
                if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='turns'").fetchone():
                    return 0
                result = db.execute(
                    "UPDATE turns SET snapshot=json_set(snapshot,'$.status','interrupted','$.pending',NULL) "
                    "WHERE json_extract(snapshot,'$.status') IN ('created','running','waiting')"
                )
                return result.rowcount
        except sqlite3.Error:
            # 恢复失败时仍允许编辑笔记。查询时另有只读中断判定。
            logging.getLogger(__name__).warning("Turn recovery unavailable")
            return 0

    def store(self, job):
        """提交前先唯一占用重放键，终态只更新相同任务。"""
        state = dict(job.state, pending=None)
        # 正文增量只在内存里。保留调用标识和决策，排除参数预览和写文件内容。
        if state["status"] not in ("completed", "cancelled", "failed"):
            state["text"] = ""
        fields = {"type", "name", "tool_call_id", "fingerprint", "allowed", "decision", "at", "ok"}
        state["calls"] = [{k: v for k, v in row.items() if k in fields} for row in state["calls"]]
        with self.lock, closing(sqlite3.connect(self.path)) as db, db:
            db.execute("CREATE TABLE IF NOT EXISTS turns(id TEXT PRIMARY KEY,replay TEXT UNIQUE,snapshot TEXT)")
            db.execute("INSERT INTO turns VALUES(?,?,?) ON CONFLICT(id) DO UPDATE SET snapshot=excluded.snapshot",
                       (job.state["turn_id"], job.request["idempotency_key"], json.dumps(state)))
