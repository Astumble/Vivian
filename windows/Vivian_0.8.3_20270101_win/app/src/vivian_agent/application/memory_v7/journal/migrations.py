"""Append-only migration numbers for the private database. Never upgrade the source copy."""
from contextlib import closing
from pathlib import Path
import sqlite3

from ..projection import STATEMENTS as PROJECTION
from ..forest import STATEMENTS as FOREST
from ..budget.migration import STATEMENTS as BUDGET
from ..scheduler import STATEMENTS as SCHEDULER
from ..facts import STATEMENTS as FACTS
from ..evidence import STATEMENTS as EVIDENCE
from ..vectors import STATEMENTS as VECTORS
from ..segments import STATEMENTS as SEGMENTS

JOURNAL = ("""CREATE TABLE IF NOT EXISTS v7_turn_journal(
    seq INTEGER PRIMARY KEY, project TEXT NOT NULL, event_id TEXT NOT NULL,
    turn_id TEXT NOT NULL, event TEXT NOT NULL, digest TEXT NOT NULL,
    payload TEXT, state TEXT NOT NULL,
    UNIQUE(project,event_id), UNIQUE(project,turn_id))""",)
MIGRATIONS = (
    (1, JOURNAL), (2, BUDGET), (3, SEGMENTS), (4, VECTORS),
    (5, EVIDENCE), (6, FACTS), (7, SCHEDULER),
    (8, PROJECTION),
    (9, FOREST),
)


def migrate(db):
    db.execute("BEGIN IMMEDIATE")
    db.execute("CREATE TABLE IF NOT EXISTS v7_migrations(number INTEGER PRIMARY KEY)")
    applied = [row[0] for row in db.execute("SELECT number FROM v7_migrations ORDER BY number")]
    if applied != [n for n, _ in MIGRATIONS][:len(applied)]:
        raise ValueError("UNKNOWN_MIGRATION")
    for number, statements in MIGRATIONS[len(applied):]:
        for sql in statements:
            db.execute(sql)
        if number == 2 and db.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='expenses'").fetchone():
            db.execute("""INSERT INTO v10_background_budget
                SELECT project,'legacy:'||id,task,day,amount,
                       CASE WHEN settled THEN 'settled' ELSE 'uncertain' END,
                       CASE WHEN settled THEN amount END FROM expenses WHERE amount>0""")
        db.execute("INSERT INTO v7_migrations VALUES(?)", (number,))


def migrate_copy(source: Path, destination: Path):
    with closing(sqlite3.connect(source.resolve().as_uri() + "?mode=ro", uri=True)) as old:
        destination.touch(exist_ok=False)
        with closing(sqlite3.connect(destination)) as new, new:
            old.backup(new)
            migrate(new)
            if new.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                raise ValueError("MIGRATION_FAILED")
