"""后台回合管理。服务订阅缓冲，控制通道直接唤醒等待任务的工作线程。"""
import hashlib
from contextlib import contextmanager
import json
import threading
import uuid
from datetime import datetime, timezone
from collections.abc import Callable, Iterator
import logging
from vivian_agent.application.events import Buffer


class AgentFailure(Exception):
    """Only stable, non-sensitive codes reach the client. Never copy exception text."""
    codes = frozenset({
        "DEEPSEEK_KEY_MISSING", "DEEPSEEK_KEY_FORMAT", "DEEPSEEK_KEY_UNREADABLE",
        "DEEPSEEK_AUTH", "DEEPSEEK_BALANCE", "DEEPSEEK_FORBIDDEN", "DEEPSEEK_LIMIT",
        "DEEPSEEK_SERVICE", "DEEPSEEK_REQUEST", "DEEPSEEK_CONNECTION",
    })

    def __init__(self, code):
        self.code = code if code in self.codes else "AGENT_UNAVAILABLE"
        super().__init__(self.code)


class Cancelled(Exception):
    """协作式取消只在事件边界生效。"""


class Job:
    """每次请求拥有独立的序号、审批状态和唤醒条件。"""

    def __init__(self, runtime, request, digest):
        """在启动后台任务前记录初始游标。"""
        self.runtime = runtime
        self.request = dict(request)
        self.tools = runtime.tools
        self.check = lambda: runtime.guard(self.request)
        self.lock = threading.Condition()
        self.start_cursor = runtime.events.cursor
        self.abort = threading.Event()
        self.decision = None
        self.stop_io = None
        self.state = dict(turn_id=uuid.uuid4().hex, agent=runtime.name, seq=0, status="created",
                          text="", pending=None, digest=digest, note_id=request["note_id"], calls=[])
        self.done = False

    def audit(self, kind: str, **fields: object) -> None:
        """仅将详情传给本地持久层。"""
        sink = getattr(self.runtime, "journal", None)
        if sink:
            try:
                sink(self, kind, fields)
            except (ValueError, OSError, TypeError):
                if kind not in ("finish", "AgentError", "Approval"):
                    raise
                logging.getLogger(__name__).warning("Local event journal unavailable")

    def boundary(self):
        """一旦取消就不再产生普通事件。"""
        if self.abort.is_set():
            raise Cancelled()

    @contextmanager
    def interruptible(self, stop):
        """将阻塞 I/O 的停止函数限制在当前调用的生命周期内。"""
        with self.lock:
            self.boundary()
            self.stop_io = stop
        try:
            yield
        finally:
            with self.lock:
                self.stop_io = None

    def interrupt(self):
        with self.lock:
            if self.done or self.abort.is_set():
                return False
            self.abort.set()
            stop = self.stop_io
            self.lock.notify_all()
        if stop is not None:
            try:
                stop()
            except OSError:
                pass  # 同时结束的套接字或子进程可能已关闭。
        return True

    def pause(self, seconds):
        """演示延迟可由取消信号立即打断。"""
        self.abort.wait(seconds)
        self.boundary()

    def emit(self, kind, **data):
        """扩展不能伪造任务生命周期，禁止在结束后追加输出。"""
        with self.lock:
            if self.done or kind not in {"TextDelta", "ToolCallRequested", "ToolResult"}:
                raise ValueError("invalid agent event")
            self._publish(kind, **data)

    def _publish(self, kind, **data):
        """保持更新快照与发布事件的顺序一致。"""
        with self.lock:
            if kind != "TurnFinished":
                self.boundary()
            state = self.state
            if kind == "TextDelta":
                state["text"] += data["text"]
            if kind in ("ToolCallRequested", "ToolResult"):
                state["calls"].append(dict(type=kind, **data))
            state["seq"] += 1
            if kind in ("TurnStarted", "ToolCallRequested", "ApprovalRequested", "ToolResult"):
                try:
                    self.runtime.save(self)
                except Exception:
                    state["seq"] -= 1
                    raise
            if kind == "TurnStarted":
                self.audit("start", agent=state["agent"], prompt=self.request["prompt"])
            elif kind == "TurnFinished":
                self.audit("finish", status=state["status"])
            elif kind in ("ToolCallRequested", "ToolResult", "ApprovalRequested", "AgentError"):
                self.audit(kind, **data)
            self.runtime.events.publish(dict(type=kind, turn_id=state["turn_id"], seq=state["seq"],
                                             ts=datetime.now(timezone.utc).isoformat(), data=data))

    def decide(self, decision):
        """决定先落盘，再允许执行线程继续。失败时不能沿用该授权。"""
        pending = self.state["pending"]
        self.state["calls"].append(dict(type="Approval", decision=decision, allowed=decision == "allow",
                                        at=datetime.now(timezone.utc).isoformat(), **pending))
        try:
            self.runtime.save(self)
        except Exception:
            self.state["calls"].pop()
            raise
        self.audit("Approval", decision=decision, **pending)
        self.decision = decision
        self.state.update(status="running", pending=None)
        self.lock.notify_all()

    def ask(self, info, raw, scope):
        """只接受当前任务的这一次决定。等待时释放条件锁。"""
        with self.lock:
            self.boundary()
            fingerprint = hashlib.sha256((raw + str(scope)).encode()).hexdigest()
            pending = dict(info, fingerprint=fingerprint)
            self.state.update(status="waiting", pending=pending)
            self.decision = None
            self.state["calls"].append(dict(type="ApprovalRequested", **pending))
            self._publish("ApprovalRequested", **pending)
            self.lock.wait_for(lambda: self.decision is not None or self.abort.is_set(), timeout=300)
            if self.decision is None:
                self.decide("cancelled" if self.abort.is_set() else "expired")
            self.boundary()
            return self.decision == "allow"

    def execute(self):
        """任一完成路径仅发布一次终态，取消后不提交成功结果。"""
        reason = "completed"
        try:
            with self.lock:
                self.state["status"] = "running"
                self._publish("TurnStarted", agent=self.runtime.name)
            self.check()
            self.runtime.run(self, self.request)
        except Cancelled:
            reason = "cancelled"
        except AgentFailure as error:
            reason = "failed"
            self.state["error_code"] = error.code
        except Exception:
            reason = "failed"
        with self.lock:
            if self.abort.is_set():
                reason = "cancelled"
                self.state.pop("error_code", None)
            self.state.update(status=reason, pending=None)
            try:
                self.state["seq"] += 1 + int(reason == "failed")
                try:
                    self.runtime.save(self)
                finally:
                    self.state["seq"] -= 1 + int(reason == "failed")
            except Exception:
                reason = "failed"
                self.state["status"] = reason
                extra = 1 if self.abort.is_set() else 2
                self.state["seq"] += extra
                try:
                    self.runtime.save(self)
                except Exception:
                    pass  # 持久层不可用时仍须发送唯一终态，旧记录按中断处理。
                finally:
                    self.state["seq"] -= extra
            if reason == "failed":
                if not self.abort.is_set():
                    self._publish("AgentError", code=self.state.get("error_code", "AGENT_UNAVAILABLE"))
            self.done = True
            self._publish("TurnFinished", reason=reason)
            self.lock.notify_all()


class Runtime:
    """协议实现。每个实例只运行一个已注册的智能体。"""

    def __init__(self, name, run, tools, guard, save, events=None, cancellable=True):
        """由启动层注入执行函数、权限与持久化。"""
        self.name, self.run, self.tools = name, run, tools
        self.guard, self.save = guard, save
        self.events = events or Buffer()
        self.jobs = {}
        self.cancellable = cancellable
        self.journal: Callable | None = None

    def health(self) -> dict:
        """声明本地运行能力，外部模型可达性由宿主报告。"""
        return {"name": self.name, "cancel": self.cancellable}

    def start_turn(self, request: dict) -> str:
        """返回编号，工作线程不占用 Qt 主线程。"""
        digest = hashlib.sha256(json.dumps(request, sort_keys=True).encode()).hexdigest()
        job = Job(self, request, digest)
        key = job.state["turn_id"]
        self.save(job)
        self.jobs[key] = job
        threading.Thread(target=job.execute, name="turn-" + key[:8], daemon=True).start()
        return key

    def stream(self, turn_id: str) -> Iterator[dict]:
        """在独立消费线程使用，遇到终态返回。"""
        cursor = self.jobs[turn_id].start_cursor
        while True:
            items = self.events.after(cursor)
            if not items and self.events.closed:
                return
            for event in items:
                cursor = event["event_id"]
                if event["turn_id"] == turn_id:
                    yield event
                    if event["type"] == "TurnFinished":
                        return

    def approve(self, turn_id: str, tool_call_id: str, decision: str) -> None:
        """检查任务、调用标识与一次性决定。"""
        job = self.jobs.get(turn_id)
        if job is None:
            raise ValueError("TURN_ALREADY_FINISHED")
        with job.lock:
            pending = job.state["pending"]
            if not pending or pending["tool_call_id"] != tool_call_id or job.decision or job.abort.is_set():
                raise ValueError("REQUEST_CONFLICT")
            if decision not in ("allow", "deny"):
                raise ValueError("INVALID_ARGUMENT")
            job.decide(decision)

    def cancel(self, turn_id: str) -> None:
        """不支持中断的宿主不返回虚假的取消成功。"""
        job = self.jobs.get(turn_id)
        if job is None:
            raise ValueError("TURN_ALREADY_FINISHED")
        if not self.cancellable or not job.interrupt():
            raise ValueError("REQUEST_CONFLICT")
