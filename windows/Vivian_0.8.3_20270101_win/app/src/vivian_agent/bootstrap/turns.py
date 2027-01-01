"""本地应用组装任务、工具、工作区权限与持久化。"""
from dataclasses import asdict
import hashlib
import json
import logging
import threading
import time
from vivian_agent.application.events import Buffer
from vivian_agent.bootstrap.orchestration import Orchestrator
from vivian_agent.application.runtime import Runtime
from vivian_agent.application.tools import ToolRegistry, ToolSpec
from vivian_agent.bootstrap.agents import AgentSpec, install
from vivian_agent.infrastructure.turn_store import TurnStore
from vivian_agent.workbench import contract
from vivian_agent.workbench.journal import Journal
from vivian_agent.shared.errors import WorkbenchError


class TurnService:
    """工作区级注册表。旧适配器继续由原有流程服务提供。"""

    def __init__(self, wb):
        """显式注册内置工具与离线演示。"""
        self.wb = wb
        self.lock = threading.RLock()
        self.closing = False
        self.store = TurnStore(wb.root)
        self.events = Buffer()
        self.tools = ToolRegistry()
        schema = dict(type="object", properties={"text": {"type": "string"}},
                      required=["text"], additionalProperties=False)
        self.tools.register(ToolSpec("count_chars", "本机统计本轮输入的字符数", schema, False, True), len_text)
        self.registry = {}
        self.transports: dict[str, str] = {}
        install(self)
        self.orchestration = Orchestrator(self)

    def register(self, name, label, fn, cancellable=True):
        """新增实现只需要一个注册项，无须修改路由。"""
        spec = AgentSpec(name, label, fn, cancellable)
        with self.lock:
            if name in self.registry or name in self.wb.flows.adapters:
                raise ValueError("duplicate agent")
            runtime = Runtime(name, spec.run, self.tools, self.guard, self.save, self.events, spec.cancellable)
            runtime.journal = self._journal
            self.registry[name] = spec.label, runtime

    def _journal(self, job, kind, fields):
        state = job.state
        Journal(self.wb.root, state["note_id"], state["turn_id"])(kind, **fields)

    def catalog(self):
        """给界面返回能力声明，不泄露内部路径。"""
        with self.lock:
            rows = []
            for name, (label, runtime) in self.registry.items():
                row = dict(id=name, label=label, kind="runtime", **runtime.health())
                if name in self.transports:
                    row["transport"] = self.transports[name]
                rows.append(row)
            return rows

    def specs(self):
        """只公布已注册工具的声明。"""
        return [asdict(spec) for spec, _ in self.tools.entries.values()]

    def guard(self, request):
        """每次审批前后从持久化元数据读取权限，避免复用旧目录。"""
        try:
            meta = self.wb.notes.read_meta(request["note_id"])
        except WorkbenchError:
            raise ValueError("NOTE_NOT_FOUND") from None
        if self.wb.flows.stopped() or any(not self.wb.zones.enforce(meta, action)["allowed"]
                                        for action in ("flow_turn", "write_note")):
            raise ValueError("PERMISSION_DENIED")
        zone = self.wb.zones.resolve(meta)
        return (meta["id"], meta["zone_id"], meta.get("agent_area", ""),
                zone["capability"], tuple(zone.get("paths", [])))

    def save(self, job):
        """开始时占用请求号，成功后在原笔记中追加本轮对话。"""
        state = job.state
        if state["status"] == "completed":
            self.guard(job.request)
            msg = (f"## [对话 {contract.utc_now()}] 智能体 · #{state['turn_id']}\n\n**用户**：{job.request['prompt']}\n\n"
                   f"**agent**：{state['text']}\n\n- 模型: Runtime/{state['agent']}\n")
            self.wb.notes.append_tab(state["note_id"], "log", msg)
            if getattr(job, "prepare_memory", None):
                job.prepare_memory()
        self.store.store(job)
        if state["status"] == "completed" and getattr(job, "commit_memory", None):
            job.commit_memory()
            job.commit_memory = None
            try:
                self.store.store(job)
            except Exception as error:
                # 任务结果已经落盘，不因补写索引状态失败而重放工具调用。
                logging.getLogger(__name__).warning("记忆状态写回失败 (%s)", type(error).__name__)

    def start(self, request):
        """同一请求仅产生一个任务，重试返回原状态。"""
        with self.lock:
            if self.closing:
                raise ValueError("REQUEST_CONFLICT")
            if request.get("confirm") is not True:
                raise ValueError("APPROVAL_REQUIRED")
            self.guard(request)
            prior = self.store.lookup(request["idempotency_key"], replay=True)
            if prior:
                if prior["digest"] != hashlib.sha256(json.dumps(request, sort_keys=True).encode()).hexdigest():
                    raise ValueError("REQUEST_CONFLICT")
                return self.snapshot(prior["turn_id"])
            if request["agent"] not in self.registry:
                raise ValueError("AGENT_NOT_FOUND")
            if any(not j.done and j.state["note_id"] == request["note_id"]
                   for _, r in self.registry.values() for j in r.jobs.values()):
                raise ValueError("REQUEST_CONFLICT")
            runtime = self.registry[request["agent"]][1]
            for key, job in list(runtime.jobs.items()):
                if job.done:
                    runtime.jobs.pop(key)
            if sum(not j.done for _, r in self.registry.values() for j in r.jobs.values()) >= 16:
                raise ValueError("REQUEST_CONFLICT")
            return self.snapshot(runtime.start_turn(request))

    def shutdown(self):
        """先停止接单，唤醒等待审批的任务，再断开事件订阅。"""
        with self.lock:
            self.closing = True
            active = [job for _, rt in self.registry.values() for job in rt.jobs.values()
                      if rt.cancellable and not job.done]
        self.orchestration.shutdown()
        deadline = time.monotonic() + 3
        for job in active:
            job.interrupt()
        for job in active:
            with job.lock:
                job.lock.wait_for(lambda: job.done, max(0, deadline - time.monotonic()))
        with self.events.cond:
            self.events.closed = True
            self.events.cond.notify_all()

    def active(self, key):
        """定位活跃任务。"""
        with self.lock:
            for _, rt in self.registry.values():
                if key in rt.jobs:
                    return rt
        return None

    def latest(self, note_id, idempotency_key=None):
        """仅恢复状态，绝不通过此路径启动任务或发送工具决定。"""
        try:
            self.wb.notes.read_meta(note_id)
        except WorkbenchError:
            raise ValueError("NOTE_NOT_FOUND") from None
        with self.lock:
            if idempotency_key:
                row = self.store.lookup(idempotency_key, replay=True)
                if not row or row["note_id"] != note_id:
                    return None
                return self.snapshot(row["turn_id"])
            key = self.store.latest_id(note_id)
            return self.snapshot(key) if key else None

    def snapshot(self, key):
        """在同一把锁下获取内容与游标，旧周期任务不自动重复执行。"""
        with self.lock:
            rt = self.active(key)
            if rt:
                job = rt.jobs[key]
                with job.lock:
                    row = dict(job.state, calls=list(job.state["calls"]), cursor=self.events.cursor)
            else:
                row = self.store.lookup(key)
                if not row:
                    raise ValueError("NOT_FOUND")
                if row["status"] in {"created", "running", "waiting"}:
                    row.update(status="interrupted", pending=None)
            row.pop("digest", None)
            row.setdefault("cursor", self.events.cursor)
            return row


def len_text(text: str) -> int:
    """演示工具不访问文件、模型或界面。"""
    return len(text)
