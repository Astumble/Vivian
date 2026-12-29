"""Host-scoped background budget. No model calls and no schema changes on open."""
from collections.abc import Callable
from contextlib import closing, contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
import sqlite3

from contracts.v1 import Reservation, Scope


def _valid_amount(value):
    return type(value) is int and 0 <= value < 2**63


@dataclass(frozen=True)
class Limits:
    call: int
    day: int
    month: int

    def __post_init__(self):
        if not all(map(_valid_amount, (self.call, self.day, self.month))):
            raise ValueError("INVALID_LIMIT")


@dataclass(frozen=True)
class Decision:
    allowed: bool
    reason: str
    reservation: Reservation | None = None


def _reservation(row: sqlite3.Row) -> Reservation:
    return Reservation(version="1", kind="reservation", project_id=row["project_id"],
                       job_id=row["job_id"], period=row["reserved_day"][:7],
                       maximum=row["maximum"], currency_unit="micro-CNY",
                       actual=row["actual"], state=row["state"])


class BudgetLedger:
    def __init__(self, database: Path, scope: Scope, limits: Limits | None = None, *,
                 clock: Callable[[], datetime] = lambda: datetime.now(UTC)):
        self._uri = database.resolve().as_uri() + "?mode=rw"
        self._scope = scope
        self._limits = limits
        self._clock = clock

    @contextmanager
    def _write(self):
        if self._scope.project_id not in self._scope.writable:
            raise PermissionError("PROJECT_DENIED")
        with closing(sqlite3.connect(self._uri, uri=True)) as db, db:
            db.row_factory = sqlite3.Row
            db.execute("BEGIN IMMEDIATE")
            yield db

    def _find(self, db, job_id):
        return db.execute("""SELECT * FROM v10_background_budget
                             WHERE project_id=? AND job_id=?""",
                          (self._scope.project_id, job_id)).fetchone()

    def reserve(self, job_id: str, purpose: str, *, maximum: int | None = None,
                local=False, endpoint=None) -> Decision:
        if (not isinstance(job_id, str) or not job_id.strip() or len(job_id) > 256
                or purpose not in ("train", "review", "research")):
            raise ValueError("INVALID_TASK")
        if maximum is not None and not _valid_amount(maximum):
            raise ValueError("INVALID_COST")
        with self._write() as db:
            row = self._find(db, job_id)
            if row:
                if (row["purpose"], row["maximum"]) != (purpose, maximum):
                    raise ValueError("JOB_CONFLICT")
                return Decision(False, "duplicate", _reservation(row))
            if local:
                if local is True and purpose == "train" and endpoint is None and not maximum:
                    return Decision(True, "offline")
                return Decision(False, "invalid_local")
            if not maximum:
                return Decision(False, "unknown_cost")
            if self._limits is None:
                return Decision(False, "unconfigured")
            if maximum > self._limits.call:
                return Decision(False, "call_limit")
            if db.execute("""SELECT 1 FROM v10_background_budget
                             WHERE state='uncertain' LIMIT 1""").fetchone():
                return Decision(False, "uncertain")
            now = self._clock()
            if now.utcoffset() is None:
                raise ValueError("TIMEZONE_REQUIRED")
            day = now.astimezone(UTC).date().isoformat()
            daily, monthly = db.execute("""
                SELECT coalesce(sum(coalesce(actual, maximum)) FILTER (WHERE reserved_day=?), 0),
                       coalesce(sum(coalesce(actual, maximum)), 0)
                FROM v10_background_budget WHERE substr(reserved_day, 1, 7)=?
            """, (day, day[:7])).fetchone()
            if daily + maximum > self._limits.day:
                return Decision(False, "day_limit")
            if monthly + maximum > self._limits.month:
                return Decision(False, "month_limit")
            row = db.execute("""INSERT INTO v10_background_budget
                                (project_id, job_id, purpose, reserved_day, maximum, state)
                                VALUES (?, ?, ?, ?, ?, 'reserved') RETURNING *""",
                             (self._scope.project_id, job_id, purpose, day, maximum)).fetchone()
            return Decision(True, "reserved", _reservation(row))

    def get(self, job_id: str) -> Reservation:
        with closing(sqlite3.connect(self._uri, uri=True)) as db:
            db.row_factory = sqlite3.Row
            row = self._find(db, job_id)
            if not row:
                raise KeyError("UNKNOWN_JOB")
            return _reservation(row)

    def settle(self, job_id: str, actual: int | None) -> Reservation:
        """None means unconfirmed. A verified bill can later resolve a hold."""
        error = None
        with self._write() as db:
            row = self._find(db, job_id)
            if not row:
                raise KeyError("UNKNOWN_JOB")
            if row["state"] == "settled":
                if type(actual) is not int or actual != row["actual"]:
                    raise ValueError("SETTLEMENT_CONFLICT")
                return _reservation(row)
            if actual is not None:
                if type(actual) is not int or actual < 0:
                    error = "INVALID_COST"
                elif actual > row["maximum"]:
                    error = "OVER_BUDGET"
            if error:
                actual = None
            state = "uncertain" if actual is None else "settled"
            row = db.execute("""UPDATE v10_background_budget SET actual=?, state=?
                                WHERE project_id=? AND job_id=? RETURNING *""",
                             (actual, state, self._scope.project_id, job_id)).fetchone()
            result = _reservation(row)
        # Commit the global stop before reporting the bad bill to the caller.
        if error:
            raise ValueError(error)
        return result
