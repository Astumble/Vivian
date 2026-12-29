"""Local fact timeline, independent of session-wide labels and model summaries."""
from datetime import date, datetime, UTC
from ..segments import reference

HALF_LIFE_DAYS = {"temporary": 7, "general": 90, "preference": 180, "decision": 365}
STATEMENTS = (
    """CREATE TABLE v14_facts(
        seq INTEGER PRIMARY KEY, project TEXT NOT NULL, name TEXT NOT NULL,
        session TEXT NOT NULL REFERENCES sessions(id), message INTEGER, start INTEGER, stop INTEGER,
        kind TEXT, since TEXT, until_day TEXT, confirmed INTEGER,
        UNIQUE(project,name,session,message,start,stop,since,confirmed))""",
    "CREATE INDEX v14_lookup ON v14_facts(project,name,since)",
)


class Facts:
    def __init__(self, memory):
        self.m = memory

    def put(self, session, name, value, *, since, until=None, kind="general", confirmed=False, message=1):
        """Store an offset within an immutable original. Dates are UTC, end exclusive."""
        if (kind not in HALF_LIFE_DAYS or type(confirmed) is not bool or
                not isinstance(name, str) or not name.strip() or not isinstance(value, str)
                or not value.strip() or type(message) is not int or message not in (0, 1)):
            raise ValueError("INVALID_FACT")
        start = date.fromisoformat(since)
        end = date.fromisoformat(until) if until is not None else None
        if end and start >= end:
            raise ValueError("INVALID_INTERVAL")
        with self.m.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = self.m._get(db, session, own=True)
            text = row[("prompt", "answer")[message]]
            a = text.index(value)
            db.execute("""INSERT INTO v14_facts(project,name,session,message,start,stop,kind,since,until_day,confirmed)
                          VALUES(?,?,?,?,?,?,?,?,?,?)
                          ON CONFLICT(project,name,session,message,start,stop,since,confirmed)
                          DO UPDATE SET kind=excluded.kind,until_day=excluded.until_day""",
                       (self.m.project, name, session, message, a, a+len(value), kind, start.isoformat(),
                        end.isoformat() if end else None, confirmed))

    def resolve(self, name, *, at=None, ceiling=None):
        day = datetime.now(UTC).date() if at is None else date.fromisoformat(at)
        with self.m.connect() as db:
            rows = db.execute("""SELECT f.*, s.id,s.prompt,s.answer,n.version,coalesce(p.level,3) level
                FROM v14_facts f JOIN sessions s ON s.id=f.session AND f.project=s.project
                JOIN nodes n USING(id) LEFT JOIN privacy p USING(id)
                WHERE f.project=? AND f.name=? AND f.since<=? AND (f.until_day IS NULL OR ?<f.until_day)
                ORDER BY f.since DESC,f.seq DESC""",
                              (self.m.project, name, day.isoformat(), day.isoformat())).fetchall()
        if ceiling is not None:
            rows = [r for r in rows if r["level"] <= min(self.m.ceiling, ceiling, 2)]
        cutoff = next((r["since"] for r in rows if r["confirmed"]), None)
        results = []
        for row in rows:
            if cutoff and row["since"] < cutoff:
                continue
            a, b, message = row["start"], row["stop"], row["message"]
            age = (day - date.fromisoformat(row["since"])).days
            results.append(dict(value=row[("prompt", "answer")[message]][a:b],
                                evidence=reference(row, message, a, b), kind=row["kind"],
                                since=row["since"], until=row["until_day"], confirmed=bool(row["confirmed"]),
                                freshness=2 ** (-age / HALF_LIFE_DAYS[row["kind"]])))
        conflict = len({r["value"] for r in results}) > 1
        for item in results:
            item["conflict"] = conflict
        return sorted(results, key=lambda r: (r["confirmed"], r["freshness"]), reverse=True)
