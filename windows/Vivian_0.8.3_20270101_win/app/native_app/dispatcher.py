"""Explicit, session-scoped CLI leases. A model never receives a seat credential."""
from dataclasses import dataclass, field
from pathlib import Path
from secrets import token_hex
import threading

from vivian_agent.hive.service import Hive
from native_app.clients import ClientExit, execute
from vivian_agent.workbench.journal import Journal, page


@dataclass
class Lease:
    room: str
    seat: str
    key: str
    prefix: list
    root: Path
    writable: bool
    budget: int
    cursor: int
    secret: str = field(default_factory=lambda: token_hex(32))
    stop: threading.Event = field(default_factory=threading.Event)
    status: str = "等待任务"
    worker: threading.Thread | None = None
    task: str = ""
    run: str = ""


def failure_reason(exc):
    """仅输出由宿主确认的错误类别。"""
    if isinstance(exc, ClientExit):
        return f"外部进程退出码 {exc.code}" if exc.code else "外部进程未返回有效结果"
    if isinstance(exc, InterruptedError):
        return "执行已中断，请检查暂停、急停或窗口关闭记录"
    if isinstance(exc, TimeoutError):
        return "外部调用超时（300 秒）"
    if isinstance(exc, FileNotFoundError):
        return "客户端或工作目录不存在"
    if isinstance(exc, PermissionError) or str(exc) == "PERMISSION_DENIED":
        return "权限不足或席位绑定已变化"
    if str(exc) == "REQUEST_CONFLICT":
        return "任务版本已变化，提交未确认"
    if isinstance(exc, ValueError):
        return "客户端响应或任务参数无效"
    return "执行中断 · " + type(exc).__name__


def recent_calls(root, rid):
    """仅匹配同一任务和修订号。旧日志缺少标识时不猜测归属。"""
    recent = {}
    for row in page(root, "room-" + rid)["rows"]:
        if row["type"] not in ("start", "finish") or not row.get("task") or not row.get("revision"):
            continue
        recent[row["task"]] = {k: row.get(k, "") for k in (
            "seat", "revision", "run", "at", "status", "error", "agent")}
    return recent


def next_step(state, lease):
    """Select one visible work item. Do not pass private messages to public task prompts."""
    seat = lease.seat
    tasks = state["tasks"]
    if state["status"] == "review" and seat == state["reviewer"]:
        items = [t["title"] + "：" + t["result"] for t in tasks.values()]
        return dict(op="review", base=state["review"]), "检查全部结果，给出复核意见和摘要。\n" + "\n".join(items)
    for task in tasks.values():
        payload = dict(base=task["rev"], task=task["id"])
        if (task["offer"] or {}).get("seat") == seat:
            return dict(op="take", **payload), ""
        if task["owner"] == seat and task["state"] == "doing":
            context = [tasks[key]["result"] for key in task["deps"]]
            return dict(op="done", **payload), "\n".join([task["title"], task["detail"], task.get("answer",""), *context])
    if state["mode"] == "divide":
        for msg in state["messages"]:
            if msg["seq"] <= lease.cursor or seat not in msg["wake"]:
                continue
            lease.cursor = msg["seq"]
            if msg["kind"] == "question" and msg["open"]:
                return dict(op="send", kind="answer", reply_to=msg["id"]), "回答以下问题。\n" + msg["content"]
            if msg["kind"] == "message" and msg["actor"] == "human":
                to = "*" if msg["to"] == "*" else "human"
                return dict(op="send", to=to, reply_to=msg["id"]), "回复用户留言。\n" + msg["content"]
    return None, ""


class Dispatcher:
    """One worker per enabled seat. Each lease has its own folder and call budget."""

    def __init__(self, wb, clients):
        self.wb = wb
        self.hive = Hive(wb.root, stopped=wb.flows.stopped)
        self.clients = clients
        self.leases = {}
        self.lock = threading.Lock()
        self.closed = False

    def request(self, data):
        try:
            with self.lock:
                if self.closed:
                    raise ValueError("窗口正在关闭。")
                rid = data["room"]
                if data["action"] == "activity":
                    self.hive.call(rid, "human")
                    return dict(ok=True, **page(self.wb.root, "room-" + rid, int(data.get("before", 0)),
                                                int(data.get("known", -1))))
                if data["action"] == "start":
                    self.start(rid, data)
                elif data["action"] == "stop":
                    self.hive.call(rid, "human", dict(op="pause"))
                    for item in self.leases.values():
                        if item.room == rid:
                            item.stop.set()
                rows = {s: dict(key=v.key, status=v.status, budget=v.budget, active=not v.stop.is_set(),
                                task=v.task, run=v.run)
                        for (r, s), v in self.leases.items() if r == rid}
                calls = recent_calls(self.wb.root, rid) if data["action"] == "status" else {}
                return dict(ok=True, clients={k: v[0] for k, v in self.clients.items()}, leases=rows, calls=calls)
        except (KeyError, ValueError, TypeError, OSError):
            return dict(ok=False, error="请检查席位是否已启动、暂停、完成或缺少客户端。")

    def start(self, rid, data):
        seat, key = data["seat"], data["client"]
        existing = self.leases.get((rid, seat))
        if existing and existing.worker.is_alive():
            raise ValueError()
        state = self.hive.call(rid, "human")
        member = state["seats"][seat]
        count = int(data["budget"])
        if not 1 <= count <= 30 or member["level"] < 1 or state["status"] in ("paused", "completed"):
            raise ValueError()
        root = self.wb.workspace / "Agents" / rid / seat
        if root.resolve() != root or data.get("confirm") is not True:
            raise ValueError()
        lease = Lease(rid, seat, key, self.clients[key][1], root, key == "codex" and
                      data.get("writable") is True, count, state["seq"])
        self.hive.bind(rid, seat, lease.secret)
        self.leases[rid, seat] = lease
        lease.worker = threading.Thread(target=self.drive, args=(lease,), daemon=True)
        lease.worker.start()

    def invoke(self, lease, call, payload, text):
        journal = Journal(self.wb.root, "room-" + lease.room)
        lease.task, lease.run = payload.get("task", ""), journal.run

        def log(kind, **fields):
            journal(kind, seat=lease.seat, task=lease.task, room=lease.room, agent=lease.key,
                    revision=payload.get("base", ""), **fields)

        log("start", operation=payload["op"], budget=lease.budget, project=str(self.wb.workspace))
        log("context", directory=str(lease.root))
        try:
            result = execute(lease.prefix, lease.key, lease.root, text[:60000], call, lease.writable, audit=log)
            call(dict(payload, content=result[:4000]))
        except Exception as exc:
            cancelled = isinstance(exc, InterruptedError) or lease.stop.is_set()
            log("finish", status="cancelled" if cancelled else "failed", error=failure_reason(exc))
            raise
        log("finish", status="completed")
        lease.task = lease.run = ""

    def drive(self, lease):
        def call(payload=None):
            if lease.stop.is_set() or self.wb.flows.stopped():
                raise InterruptedError()
            state = self.hive.call(lease.room, lease.seat, payload, secret=lease.secret)
            if state["status"] == "paused":
                raise InterruptedError()
            return state

        try:
            while not lease.stop.is_set():
                state = call()
                if state["status"] == "completed":
                    lease.status = "已完成"
                    return
                if not lease.budget:
                    lease.status = "调用额度已用完"
                    return
                payload, prompt = next_step(state, lease)
                if not payload:
                    lease.status = "等待任务"
                    lease.stop.wait(1.2)
                    continue
                if payload["op"] == "take":
                    call(payload)
                    continue
                lease.status = "正在复核" if payload["op"] == "review" else "执行中"
                lease.budget -= 1
                text = "房间目标：" + state["goal"] + "\n只处理本次请求，直接返回结果。\n" + prompt
                self.invoke(lease, call, payload, text)
        except Exception as exc:
            lease.status = "已停止 · " + failure_reason(exc)
        finally:
            lease.stop.set()

    def close(self):
        with self.lock:
            self.closed = True
            workers = list(self.leases.values())
            for lease in workers:
                lease.stop.set()
        for lease in workers:
            lease.worker.join(2)
