import asyncio
from threading import Event
from vivian_agent.serving import ServingEngine


def test_shutdown_closes_pending_tasks():
    started = Event()
    closed = Event()

    class Loop:
        async def run(self):
            try:
                started.set()
                await asyncio.Event().wait()
            finally:
                closed.set()

        def stop(self):
            pass

    engine = ServingEngine(Loop(), build_spine=False)
    for _ in range(2):
        started.clear()
        closed.clear()
        engine.start()
        try:
            assert started.wait(3)
        finally:
            engine.stop()
            engine.stop()
        assert closed.is_set()
        assert not engine._thread.is_alive() and engine._loop.is_closed()


def test_legacy_workbench_export():
    from vivian_agent.workbench import WorkbenchService
    from vivian_agent.workbench.api import WorkbenchService as service
    assert WorkbenchService is service
