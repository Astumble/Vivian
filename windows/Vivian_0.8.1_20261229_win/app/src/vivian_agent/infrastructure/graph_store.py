"""基础设施层。在工作区按需建立编排日志，向本地宿主提供 SQLite 检查点。"""
import json
import sqlite3
from contextlib import closing
from pathlib import Path
from typing import Any

from vivian_agent.infrastructure.storage import safe

GRAPHS = "orchestration.sqlite3"


def database(root: Path) -> Path:
    """SQLite 也会打开同名边车文件，所有路径都必须在工作区内。"""
    for suffix in ("", "-wal", "-shm", "-journal"):
        item = safe(root, GRAPHS + suffix)
        if item.exists() and (not item.is_file() or item.stat().st_nlink != 1):
            raise ValueError("INVALID_ARGUMENT")
    return root / GRAPHS


class GraphStore:
    """仅保存一次性请求和可恢复进度，编排定义仍由原有仓库保存。"""

    def __init__(self, root: Path) -> None:
        """只读打开旧工作区时不创建数据库。"""
        self.root = root

    def saver(self) -> Any:
        """每段运行独享连接。审批等待时关闭，恢复时按 thread_id 查找。"""
        from langgraph.checkpoint.sqlite import SqliteSaver

        return SqliteSaver.from_conn_string(str(database(self.root)))

    def lookup(self, request: str | None = None) -> dict | None:
        """回查已有请求或最近一次运行，不触发执行。"""
        path = database(self.root)
        if not path.exists():
            return None
        query = "SELECT request, revision, snapshot FROM graph_runs"
        query += " ORDER BY rowid DESC LIMIT 1" if request is None else " WHERE request=?"
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
            row = db.execute(query, () if request is None else (request,)).fetchone()
        if row is None:
            return None
        return dict(request=row[0], revision=row[1], **json.loads(row[2]))

    def write(self, request: str, revision: int, snapshot: dict) -> int:
        """唯一约束去重启动请求，审批按版本提交，过期宿主不能重复消费。"""
        payload = json.dumps(snapshot, ensure_ascii=False, allow_nan=False)
        with closing(sqlite3.connect(database(self.root))) as db, db:
            if revision == 0:
                db.execute("CREATE TABLE IF NOT EXISTS graph_runs("
                           "request TEXT PRIMARY KEY, revision INTEGER NOT NULL, snapshot TEXT NOT NULL)")
                result = db.execute("INSERT OR IGNORE INTO graph_runs VALUES (?,1,?)", (request, payload))
            else:
                result = db.execute("UPDATE graph_runs SET revision=revision+1,snapshot=? "
                                    "WHERE request=? AND revision=?", (payload, request, revision))
            if result.rowcount != 1:
                raise ValueError("REQUEST_CONFLICT")
        return revision + 1
