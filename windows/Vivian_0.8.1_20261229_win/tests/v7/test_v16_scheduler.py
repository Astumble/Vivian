from concurrent.futures import ThreadPoolExecutor
from threading import Event
import pytest
from vivian_agent.application.memory import Memory
from vivian_agent.application.memory_v7.budget import Limits


def test_interaction_first_then_exactly_one_resume(tmp_path):
    m = Memory(tmp_path / "db", "a")
    work = m.scheduler
    assert work.enqueue("train", "train", steps=2, offline=True)
    assert not work.enqueue("train", "train", steps=2, offline=True)
    events = []
    def run(job, step):
        events.append((job, step))
    for state in ("cancel", "approval", "busy"):
        assert work.tick(run, foreground=state) == state
    assert not events
    assert work.tick(run) == "checkpoint"
    assert work.tick(run, free_mb=10) == "paused"
    assert work.tick(run, cpu_percent=99) == "paused"
    resumed = Memory(m.path, "a").scheduler
    assert resumed.tick(run) == "done"
    assert resumed.tick(run) == "idle"
    assert events == [("train", 0), ("train", 1)]


def test_budget_rejection_does_not_starve_local_jobs(tmp_path):
    work = Memory(tmp_path / "db", "alpha").scheduler
    limits = Limits(4, 5, 6)
    work.enqueue("expensive", "research", maximum=5)
    assert work.tick(lambda *_: pytest.fail(), limits=limits) == "call_limit"
    work.enqueue("local", "organize", offline=True)
    assert work.tick(lambda *_: None, limits=limits) == "done"
    with pytest.raises(ValueError):
        work.enqueue("fake", "research", offline=True)


def test_restart_does_not_repeat_paid_call_or_bill(tmp_path):
    m = Memory(tmp_path / "db", "alpha")
    work = m.scheduler
    work.enqueue("j", "research", maximum=5)
    limits = Limits(5, 5, 6)
    calls = []
    def fail(job, step):
        calls.append(job)
        raise SystemExit
    with pytest.raises(SystemExit):
        work.tick(fail, limits=limits)
    resumed = Memory(m.path, "alpha").scheduler
    resumed.recover()
    assert resumed.tick(fail, limits=limits) == "idle" and calls == ["j"]
    assert m.budget().get("queue:j").state == "uncertain"
    assert m.budget().settle("queue:j", 2).actual == 2
    resumed.recover()
    assert resumed.status("j")["state"] == "done"
    resumed.enqueue("second", "research", maximum=3)
    assert resumed.tick(lambda *_: 2, limits=limits) == "done"
    assert m.budget().get("queue:second").actual == 2


def test_two_workers_do_not_repeat_a_slice(tmp_path):
    m = Memory(tmp_path / "db", "alpha")
    m.scheduler.enqueue("one", "organize", offline=True)
    entered, release = Event(), Event()
    def run(*args):
        entered.set()
        assert release.wait(10)
    with ThreadPoolExecutor(max_workers=1) as pool:
        started = pool.submit(m.scheduler.tick, run)
        try:
            assert entered.wait(5)
            assert m.scheduler.tick(lambda *_: pytest.fail()) == "idle"
        finally:
            release.set()
        assert started.result() == "done"
