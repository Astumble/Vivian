"""A stack of immutable task checkpoints, independent of semantic clusters."""
import re
import sqlite3

_OPEN = re.compile(r"^(?:我们|请|那)?(?:先)?(?:插个问题|插一句|岔开一下|开个支线|开一个子任务|切到子任务|另开一个话题|暂停主任务|暂停一下主线|顺便问一下)")
_RETURN = re.compile(r"(?:回到|回去继续|返回|接着|继续)(?:之前的?|刚才的?|刚刚的?|上一个|上一级|原来的?|主)(?:那个|那件事|话题|任务|工作|问题|主线|线)?[吧了啊。！!，,\s]*$")
_MAIN = re.compile(r"(?:返回|回到|继续)(?:原来的?)?主(?:任务|线)")


def install(db: sqlite3.Connection) -> None:
    db.execute("""CREATE TABLE IF NOT EXISTS v8_task_path(
        source TEXT PRIMARY KEY REFERENCES sessions(id),
        branch TEXT REFERENCES sessions(id), resume TEXT REFERENCES sessions(id))""")


def returning(query: str) -> bool:
    text = query.strip()
    return bool(_RETURN.search(text) and not re.search("不要|别再|不想|不能|不用|是否|能否", text))


def _checkpoint(db, project, note, key, ceiling):
    if not key:
        return None
    return db.execute("""SELECT s.id,s.project,n.version,n.summary,
        coalesce(v.branch,s.id) AS branch,coalesce(v.resume,s.parent) AS resume
        FROM sessions s JOIN threads t USING(id) JOIN nodes n USING(id) JOIN privacy p USING(id)
        LEFT JOIN v8_task_path v ON v.source=s.id
        WHERE s.id=? AND s.project=? AND t.note=? AND p.level<=?""",
        (key, project, note, min(ceiling, 2))).fetchone()


def _destination(db, project, note, current, ceiling, query):
    seen = set()
    while current and current["resume"] and current["id"] not in seen:
        seen.add(current["id"])
        current = _checkpoint(db, project, note, current["resume"], ceiling)
        if not _MAIN.search(query) or not current or not current["resume"]:
            return current
    return None


def record(db: sqlite3.Connection, key: str, project: str, ceiling: int) -> None:
    """Only committed turns move the cursor. Reindex and replay are idempotent."""
    row = db.execute("""SELECT s.prompt,s.parent,t.note,t.previous FROM sessions s JOIN threads t USING(id)
        JOIN privacy p USING(id) WHERE s.id=? AND s.project=? AND p.level<=?
        AND NOT EXISTS (SELECT 1 FROM v8_task_path WHERE source=s.id)""",
        (key, project, min(ceiling, 2))).fetchone()
    if not row:
        return
    query, parent, note, previous = row
    current = _checkpoint(db, project, note, parent or previous, ceiling)
    branch, resume = key, None
    if current:
        if parent or _OPEN.search(query.strip()):
            resume = current["id"]
        else:
            if returning(query):
                current = _destination(db, project, note, current, ceiling, query) or current
            branch, resume = current["branch"], current["resume"]
    db.execute("INSERT OR IGNORE INTO v8_task_path VALUES(?,?,?)", (key, branch, resume))


def resume(db: sqlite3.Connection, project: str, note: str, key: str, ceiling: int, query: str) -> dict | None:
    current = _checkpoint(db, project, note, key, ceiling)
    row = _destination(db, project, note, current, ceiling, query)
    if not row:
        return None
    return dict(id=row["id"], project=row["project"], version=row["version"], summary=row["summary"],
                context="resume")
