"""Single serial production worker. Real-time commands do not wait for it."""

from concurrent.futures import ThreadPoolExecutor
from threading import Event, RLock
from uuid import uuid4
import time

from .profile import read, save, slug, within


class Cancelled(Exception):
    pass


class Pending(Exception):
    pass


class Tasks:
    def __init__(self, root, worker):
        self.root = within(root, "jobs")
        self.worker = worker
        self.pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="live2d-job")
        self.events = {}
        self.lock = RLock()

    def path(self, key):
        return within(self.root, slug(key) + ".json")

    def get(self, task):
        with self.lock:
            row = read(self.path(task))
            if row["status"] in ("queued", "running") and task not in self.events:
                row.update(status="interrupted", error="上次会话中断，可从已完成阶段恢复")
            return row

    def status(self, task):
        return {k: v for k, v in self.get(task).items() if k not in ("args", "request_id")}

    def list(self):
        files = sorted(self.root.glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True)
        return dict(tasks=[self.status(p.stem) for p in files[:15]])

    def submit(self, op, args, request_id):
        with self.lock:
            key = "req-" + request_id if request_id else "job-" + uuid4().hex
            if self.path(key).exists():
                row = self.get(key)
                if (op, args) != (row["op"], row["args"]):
                    raise ValueError("作业编号冲突")
                return self.status(key)
            if len(self.events) >= 12:
                raise ValueError("作业队列已满")
            row = dict(
                task=key,
                op=op,
                args=args,
                request_id=request_id,
                progress=0,
                checkpoint="",
                created=time.time(),
                attempt=0,
            )
            return self.launch(row)

    def launch(self, row):
        key = row["task"]
        row.update(status="queued", error="", attempt=row["attempt"] + 1)
        save(self.path(key), row)
        cancel = self.events[key] = Event()
        self.pool.submit(self.run, row, cancel)
        return self.status(key)

    def resume(self, task):
        with self.lock:
            row = self.get(task)
            if row["status"] not in ("cancelled", "interrupted", "failed", "pending"):
                raise ValueError("作业当前无法恢复")
            return self.launch(row)

    def cancel(self, task):
        with self.lock:
            if task in self.events:
                self.events[task].set()
            return self.status(task)

    def run(self, row, cancel):
        key = row["task"]

        def progress(n, checkpoint=None):
            if cancel.is_set():
                raise Cancelled()
            with self.lock:
                row.update(progress=n, status="running")
                if checkpoint:
                    row["checkpoint"] = checkpoint
                save(self.path(key), row)

        try:
            progress(row["progress"])
            result = self.worker(row, progress, cancel)
            final = dict(status="done", progress=100, result=result)
        except Cancelled:
            final = dict(status="cancelled")
        except Pending as error:
            final = dict(status="pending", error=str(error))
        except Exception as error:
            final = dict(status="failed", error="作业未完成 · " + type(error).__name__)
        with self.lock:
            self.events.pop(key, None)
            row.update(**final)
            save(self.path(key), row)

    def stop(self):
        with self.lock:
            for cancel in self.events.values():
                cancel.set()

    def close(self):
        self.stop()
        self.pool.shutdown(wait=True)
