"""在工作线程拥有的事件循环中清理未完成的任务。"""
import asyncio
import threading


def serve_loop(loop: asyncio.AbstractEventLoop, agent) -> None:
    """即使宿主在任务等待期间退出，也要给 finally 块执行的机会。"""
    asyncio.set_event_loop(loop)
    try:
        loop.create_task(agent.run())
        loop.run_forever()
    finally:
        try:
            pending = asyncio.all_tasks(loop)
            for task in pending:
                task.cancel()
            if pending:
                loop.run_until_complete(asyncio.gather(*pending, return_exceptions=True))
            loop.run_until_complete(loop.shutdown_asyncgens())
        finally:
            asyncio.set_event_loop(None)
            loop.close()


def request_stop(loop: asyncio.AbstractEventLoop, thread: threading.Thread | None) -> None:
    """只等待独立线程，避免在工作线程上自等待。"""
    if not loop.is_closed():
        try:
            loop.call_soon_threadsafe(loop.stop)
        except RuntimeError:
            if not loop.is_closed():
                raise
    if thread is not None and thread is not threading.current_thread():
        thread.join(timeout=2)
