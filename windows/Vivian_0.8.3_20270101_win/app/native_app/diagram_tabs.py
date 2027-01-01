"""Per-document storage behind one desktop session, one tree and a single Qt window."""
from dataclasses import dataclass
from pathlib import Path
from secrets import token_hex
from threading import RLock

from PySide6.QtCore import QLockFile

from vivian_agent.bootstrap.workspace import close_workbench
from vivian_agent.config import DESKTOP_LOCK
from native_app.studio import LOCK


@dataclass
class Diagram:
    key: str
    path: Path
    service: object
    panels: dict
    lock: QLockFile
    requests: int = 0

    def busy(self):
        turns = self.service.workbench.turns
        with turns.lock:
            if any(not job.done for _, runtime in turns.registry.values() for job in runtime.jobs.values()):
                return True
        dispatcher = getattr(self.service, "dispatcher", None)
        if dispatcher:
            with dispatcher.lock:
                return any(x.worker and x.worker.is_alive() for x in dispatcher.leases.values())
        return False

    def close(self):
        try:
            dispatcher = getattr(self.service, "dispatcher", None)
            if dispatcher:
                dispatcher.close()
            close_workbench(self.service.workbench)
        finally:
            self.lock.unlock()


class DiagramTabs:
    """Only keys issued after a validated Studio open can select another store."""
    def __init__(self, studio, build):
        self.studio = studio
        self.build = build
        self.tabs = {}
        self.guard = RLock()
        self.stopping = False

    def acquire(self, key):
        with self.guard:
            tab = self.tabs.get(key)
            if tab:
                tab.requests += 1
            return tab

    def release(self, tab):
        with self.guard:
            tab.requests -= 1

    def _close(self, key):
        with self.guard:
            tab = self.tabs.get(key)
            if not tab:
                return dict(ok=True)
            if tab.requests or tab.busy():
                return dict(ok=False, error="流程图正在保存或执行任务，请稍后再关闭。")
            del self.tabs[key]
        tab.close()
        return dict(ok=True)

    def request(self, data):
        op = data.get("action")
        if op not in ("open","create","create-in-folder","close-tab"):
            return self.studio.request(data)
        with LOCK:
            if self.stopping:
                return dict(ok=False,error="工作台正在关闭。")
            if op == "close-tab":
                return self._close(data.get("tab"))
            result = self.studio.request(data)
            if not result["ok"] or result.get("current"):
                return result
            path = Path(result["path"])
            with self.guard:
                for tab in self.tabs.values():
                    if tab.path == path:
                        return dict(result, tab=tab.key)
            lock = QLockFile(str(path / DESKTOP_LOCK))
            if not lock.tryLock(0):
                return dict(ok=False,error="流程图被另一工作台占用或目录不可写，请先检查旧窗口。")
            try:
                service, panels = self.build(path)
                key = token_hex(16)
                with self.guard:
                    self.tabs[key] = Diagram(key, path, service, panels, lock)
            except Exception:
                lock.unlock()
                raise
            return dict(result, tab=key)

    def shutdown(self):
        with LOCK, self.guard:
            self.stopping = True
            tabs = list(self.tabs.values())
            self.tabs.clear()
        for tab in tabs:
            tab.close()
