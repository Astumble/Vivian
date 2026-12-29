"""Cooperative, host-driven queue. No daemon, timers or network operations."""
from math import isfinite

STATEMENTS = (
    """CREATE TABLE v16_jobs(
        seq INTEGER PRIMARY KEY, project TEXT, job TEXT, purpose TEXT, steps INTEGER,
        offline INTEGER, maximum INTEGER, cursor INTEGER DEFAULT 0,
        state TEXT DEFAULT 'queued', attempts INTEGER DEFAULT 0, UNIQUE(project,job))""",
    "CREATE INDEX v16_ready ON v16_jobs(project,state,seq)",
)


class Scheduler:
    def __init__(self, memory):
        self.m = memory

    def enqueue(self, job, purpose, *, steps=1, offline=False, maximum=None):
        if (not isinstance(job, str) or not job.strip() or len(job) > 250
                or type(steps) is not int or not 1 <= steps < 2**63 or type(offline) is not bool
                or maximum is not None and (type(maximum) is not int or not 0 <= maximum < 2**63)):
            raise ValueError("INVALID_TASK")
        if offline:
            if purpose not in ("train", "organize") or maximum:
                raise ValueError("INVALID_LOCAL_TASK")
        elif steps != 1 or purpose not in ("train", "review", "research"):
            raise ValueError("INVALID_PAID_TASK")
        spec = (purpose, steps, offline, maximum)
        with self.m.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("""SELECT purpose,steps,offline,maximum FROM v16_jobs
                                WHERE project=? AND job=?""", (self.m.project, job)).fetchone()
            if row:
                if tuple(row) != spec:
                    raise ValueError("JOB_CONFLICT")
                return False
            db.execute("INSERT INTO v16_jobs(project,job,purpose,steps,offline,maximum) VALUES(?,?,?,?,?,?)",
                       (self.m.project, job, *spec))
            return True

    def status(self, job):
        with self.m.connect() as db:
            row = db.execute("SELECT state,cursor,steps FROM v16_jobs WHERE project=? AND job=?",
                             (self.m.project, job)).fetchone()
            if not row:
                raise KeyError("UNKNOWN_JOB")
            return dict(row)

    def _finish(self, job, state, advance=0):
        with self.m.connect() as db:
            db.execute("UPDATE v16_jobs SET state=?,cursor=cursor+? WHERE project=? AND job=?",
                       (state, advance, self.m.project, job))
        return state

    def recover(self):
        """Run once under the host startup lock, before admitting workers."""
        with self.m.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            rows = db.execute("""SELECT j.job,j.offline,b.state FROM v16_jobs j
                LEFT JOIN v10_background_budget b ON b.project_id=j.project AND b.job_id='queue:'||j.job
                WHERE j.project=? AND j.state IN ('running','uncertain')""", (self.m.project,)).fetchall()
            for job, offline, bill in rows:
                if offline or bill is None:
                    state = "queued"
                elif bill == "settled":
                    state = "done"
                else:
                    state = "uncertain"
                    db.execute("""UPDATE v10_background_budget SET state='uncertain'
                                  WHERE project_id=? AND job_id=? AND state='reserved'""",
                               (self.m.project, "queue:" + job))
                db.execute("""UPDATE v16_jobs SET state=?, cursor=CASE WHEN ?='done' THEN steps ELSE cursor END
                              WHERE project=? AND job=?""", (state, state, self.m.project, job))

    def tick(self, run, *, foreground="idle", free_mb=1024, cpu_percent=0, limits=None):
        """One bounded checkpoint per tick. Paid handlers return verified micro-CNY or None."""
        if foreground in ("cancel", "approval", "busy"):
            return foreground
        if (foreground != "idle" or type(free_mb) is not int or free_mb < 0
                or type(cpu_percent) not in (int, float) or not isfinite(cpu_percent)
                or not 0 <= cpu_percent <= 100):
            raise ValueError("INVALID_RESOURCE_SAMPLE")
        with self.m.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("""SELECT * FROM v16_jobs WHERE project=?
                    AND state IN ('queued','paused','waiting')
                    ORDER BY state='waiting',attempts,seq LIMIT 1""", (self.m.project,)).fetchone()
            if not row:
                return "idle"
            if free_mb < 512 or cpu_percent >= 85:
                db.execute("UPDATE v16_jobs SET state='paused' WHERE seq=?", (row["seq"],))
                return "paused"
            db.execute("UPDATE v16_jobs SET state='running', attempts=attempts+1 WHERE seq=?", (row["seq"],))
        job = row["job"]
        if row["offline"]:
            try:
                run(job, row["cursor"])
            except Exception:
                self._finish(job, "paused")
                raise
            if row["cursor"] + 1 == row["steps"]:
                return self._finish(job, "done", 1)
            self._finish(job, "queued", 1)
            return "checkpoint"
        budget = self.m.budget(limits)
        key = "queue:" + job
        decision = budget.reserve(key, row["purpose"], maximum=row["maximum"])
        if not decision.allowed:
            self._finish(job, "waiting" if decision.reason != "duplicate" else "uncertain")
            return decision.reason
        budget.settle(key, None)
        try:
            bill = budget.settle(key, run(job, 0))
        except Exception:
            self._finish(job, "uncertain")
            raise
        if bill.state != "settled":
            return self._finish(job, "uncertain")
        return self._finish(job, "done", 1)
