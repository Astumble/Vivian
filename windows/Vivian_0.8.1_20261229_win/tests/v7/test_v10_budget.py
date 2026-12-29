"""Offline acceptance at the V10 port. Only the host supplies scope, caps and UTC clock."""
from contextlib import closing
from datetime import UTC, datetime
import sqlite3

import pytest

from contracts.v1 import Scope, decode
from vivian_agent.application.memory_v7.budget import BudgetLedger, Limits
from vivian_agent.application.memory_v7.budget.migration import STATEMENTS


@pytest.fixture
def database(tmp_path):
    path = tmp_path / "memory.sqlite"
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("BEGIN")
        for statement in STATEMENTS:
            db.execute(statement)
    return path


def ledger(database, project="alpha", *, limits=Limits(call=10, day=12, month=20),
           instant="2026-12-30T12:00:00Z", writable=True):
    scope = Scope(version="1", project_id=project, readable=(project,),
                  writable=(project,) if writable else (), privacy=2,
                  purpose="learn", policy_version="test")
    return BudgetLedger(database, scope, limits, clock=lambda: datetime.fromisoformat(instant))


def test_single_job_reserves_once_and_round_trips_v1(database):
    book = ledger(database)
    assert book.reserve("too-big", "review", maximum=11).reason == "call_limit"
    decision = book.reserve("j1", "review", maximum=10)
    assert decision.allowed
    hold = decision.reservation
    assert decode(hold.model_dump_json()) == hold
    assert (hold.project_id, hold.job_id, hold.state, hold.maximum, hold.actual,
            hold.currency_unit, hold.period) == ("alpha", "j1", "reserved", 10, None,
                                                "micro-CNY", "2026-12")
    replay = ledger(database).reserve("j1", "review", maximum=10)
    assert not replay.allowed and replay.reservation == hold
    with pytest.raises(ValueError, match="JOB_CONFLICT"):
        book.reserve("j1", "research", maximum=10)
    with pytest.raises(ValueError, match="JOB_CONFLICT"):
        book.reserve("j1", "review", maximum=9)


def test_two_projects_compete_for_one_global_balance(database):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    start = Barrier(2)

    def compete(project):
        book = ledger(database, project)
        start.wait(timeout=10)
        return book.reserve("same-id", "review", maximum=8)

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(compete, ("alpha", "beta")))
    assert sorted(d.reason for d in results) == ["day_limit", "reserved"]
    winner, = [d.reservation.project_id for d in results if d.allowed]
    loser = "beta" if winner == "alpha" else "alpha"
    assert ledger(database, loser).reserve("same-id", "research", maximum=4).allowed
    assert ledger(database).reserve("overflow", "train", maximum=1).reason == "day_limit"


def test_settlement_is_scoped_and_only_releases_the_difference_once(database):
    first = ledger(database)
    first.reserve("j1", "review", maximum=10)
    with pytest.raises(KeyError):
        ledger(database, "beta").settle("j1", 0)
    with pytest.raises(PermissionError, match="PROJECT_DENIED"):
        ledger(database, writable=False).settle("j1", 0)
    bill = first.settle("j1", 3)
    assert (bill.state, bill.maximum, bill.actual) == ("settled", 10, 3)
    reopened = ledger(database)
    assert reopened.settle("j1", 3) == reopened.get("j1") == bill
    assert not reopened.reserve("j1", "review", maximum=10).allowed
    with pytest.raises(ValueError, match="SETTLEMENT_CONFLICT"):
        reopened.settle("j1", 0)
    assert reopened.get("j1") == bill
    assert ledger(database, "beta").reserve("j2", "review", maximum=9).allowed
    assert reopened.reserve("j3", "review", maximum=1).reason == "day_limit"


def test_utc_boundaries_and_late_bill_stay_in_original_period(database):
    before = ledger(database, instant="2026-12-31T07:59:59+08:00")
    assert before.reserve("old", "review", maximum=10).allowed
    assert before.reserve("early", "review", maximum=3).reason == "day_limit"
    midnight = ledger(database, instant="2026-12-31T08:00:00+08:00")
    assert midnight.reserve("last", "research", maximum=10).allowed
    assert midnight.reserve("overflow", "train", maximum=1).reason == "month_limit"
    january = ledger(database, instant="2027-01-01T00:00:00Z")
    assert january.reserve("new", "review", maximum=10).reservation.period == "2027-01"
    assert january.settle("last", 8).period == "2026-12"
    assert january.reserve("last", "research", maximum=10).reason == "duplicate"
    assert midnight.reserve("released", "review", maximum=2).allowed
    assert midnight.reserve("more", "train", maximum=1).reason == "month_limit"
    assert january.reserve("too-many", "train", maximum=3).reason == "day_limit"


def test_naive_clock_cannot_silently_choose_machine_timezone(database):
    with pytest.raises(ValueError, match="TIMEZONE_REQUIRED"):
        ledger(database, instant="2026-12-31T23:59:59").reserve("x", "train", maximum=1)


def test_missing_bill_stops_new_paid_jobs_across_projects_and_months(database):
    first = ledger(database)
    first.reserve("open", "review", maximum=10)
    pending = first.settle("open", None)
    assert (pending.state, pending.maximum, pending.actual) == ("uncertain", 10, None)
    assert ledger(database).settle("open", None) == pending
    other = ledger(database, "beta", instant="2027-01-01T00:00:00Z")
    decision = other.reserve("pause", "research", maximum=1)
    assert not decision.allowed and decision.reason == "uncertain" and decision.reservation is None
    assert first.settle("open", 0).actual == 0
    assert other.reserve("pause", "research", maximum=1).allowed
    assert first.reserve("released", "train", maximum=10).allowed


@pytest.mark.parametrize("amount", [11, 2**70, -1, False, 1.5, "3"])
def test_bad_or_excess_bill_is_rejected_and_holds_funds(database, amount):
    book = ledger(database)
    book.reserve("job", "review", maximum=10)
    with pytest.raises(ValueError, match="OVER_BUDGET|INVALID_COST"):
        book.settle("job", amount)
    hold = ledger(database).get("job")
    assert (hold.state, hold.maximum, hold.actual) == ("uncertain", 10, None)
    assert ledger(database, "beta").reserve("next", "train", maximum=1).reason == "uncertain"
    assert book.settle("job", 10).state == "settled"
    assert book.reserve("next", "train", maximum=3).reason == "day_limit"


@pytest.mark.parametrize("endpoint", [None, "http://localhost:1234", "http://127.0.0.1/v1",
                                      "http://[::1]", "https://model.invalid"])
@pytest.mark.parametrize("maximum", [None, 0])
def test_no_address_proves_a_job_is_free(database, endpoint, maximum):
    book = ledger(database)
    result = book.reserve("check", "review", maximum=maximum, endpoint=endpoint)
    assert not result.allowed and result.reason == "unknown_cost"
    with pytest.raises(KeyError):
        book.get("check")


def test_only_explicit_offline_training_can_skip_budget(database):
    book = ledger(database, limits=None)
    assert book.reserve("paid", "review", maximum=1).reason == "unconfigured"
    assert not book.reserve("train", "train").allowed
    assert not book.reserve("review", "review", local=True).allowed
    assert not book.reserve("proxy", "train", local=True, endpoint="http://localhost").allowed
    assert not book.reserve("paid", "train", local=True, maximum=1).allowed
    assert book.reserve("offline", "train", local=True).allowed
    active = ledger(database)
    active.reserve("paid", "review", maximum=10)
    active.settle("paid", None)
    decision = active.reserve("local", "train", local=True)
    assert decision.allowed and decision.reservation is None
    assert not active.reserve("external", "train", maximum=1).allowed


@pytest.mark.parametrize("invalid", [True, -1, 1.0, "1", 2**63])
def test_strict_integer_costs_and_limits(database, invalid):
    with pytest.raises(ValueError, match="INVALID_LIMIT"):
        Limits(call=10, day=invalid, month=20)
    with pytest.raises(ValueError, match="INVALID_COST"):
        ledger(database).reserve("job", "review", maximum=invalid)


def test_scope_and_job_inputs_cannot_bypass_admission(database):
    with pytest.raises(PermissionError, match="PROJECT_DENIED"):
        ledger(database, writable=False).reserve("job", "review", maximum=1)
    for job_id, purpose in [(" ", "review"), ("job", "foreground"), (42, "review")]:
        with pytest.raises(ValueError, match="INVALID_TASK"):
            ledger(database).reserve(job_id, purpose, maximum=1)
    assert ledger(database).reserve("job", "review", maximum=1).allowed


def test_legacy_costs_cannot_escape_new_global_limit(tmp_path):
    from vivian_agent.application.memory import Memory
    from vivian_agent.application.memory_v7.journal.migrations import migrate_copy
    old = tmp_path / "old.sqlite"
    with closing(sqlite3.connect(old)) as db, db:
        db.execute("CREATE TABLE expenses(id INTEGER PRIMARY KEY,project,task,day,amount,settled)")
        db.execute("INSERT INTO expenses VALUES (1,'alpha','review','2026-12-30',7,0)")
    new = tmp_path / "new.sqlite"
    migrate_copy(old, new)
    other = ledger(new, "beta")
    assert other.reserve("job", "review", maximum=6).reason == "uncertain"
    Memory(new, "alpha").settle(1, 7)
    assert other.reserve("job", "review", maximum=6).reason == "day_limit"
    assert other.reserve("job", "review", maximum=5).allowed
