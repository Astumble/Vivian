"""One bounded, opt-in graph per workspace. Never run a saved graph automatically."""
from copy import deepcopy
from hashlib import sha256
from threading import Event, RLock, Thread
import time
from uuid import uuid4

from vivian_agent.application.orchestration import drive, reachable
from vivian_agent.evolution.budget import BudgetLimits, BudgetTracker
from vivian_agent.workbench.adapters import TurnRequest, note_input
from vivian_agent.workbench.graph import outgoing


class Halt(Exception):
    pass


def destinations(wb):
    edges = wb.edges.list()
    return {note["id"]: {edge["to"] for edge in outgoing(edges, note["id"], auto_only=False)}
            for note in wb.notes.list_notes()}


def binding(turns, key):
    scope = turns.guard({"note_id": key})
    note = turns.wb.notes.read(key)
    return scope, sha256(note_input(note, "").encode()).digest()


class GraphRun:
    def __init__(self, turns, plan, request_id):
        self.turns = turns
        self.wb = turns.wb
        self.id = uuid4().hex
        self.request_id = request_id
        self.plan = deepcopy(plan)
        self.bindings = {key: binding(turns, key) for key in plan["steps"]}
        self.lock = RLock()
        self.stop = Event()
        self.answer = Event()
        self.budget = BudgetTracker(BudgetLimits.from_dict({"max_api_calls": plan["limit"], "max_seconds": 300}))
        self.end = time.monotonic() + 300
        self.row = dict(id=self.id, active=True, status="running", current=plan["entry"], history=[],
                        plan=self.plan, pending=None, message="正在编译流程", output="")
        self.worker = Thread(target=self.run, daemon=True, name="orchestration")

    def snapshot(self):
        with self.lock:
            return deepcopy(self.row)

    def update(self, **values):
        with self.lock:
            self.row.update(values)

    def check(self, key=None):
        if self.stop.is_set() or self.turns.closing or self.wb.flows.stopped():
            raise Halt("已停止")
        if time.monotonic() >= self.end:
            raise Halt("已达到 300 秒上限")
        if key:
            if len(self.row["history"]) >= self.plan["limit"]:
                raise Halt("已达到步骤上限")
            reachable(self.plan, destinations(self.wb))
            if binding(self.turns, key) != self.bindings[key]:
                raise Halt("笔记内容或权限范围已变化，请重新检查流程")

    def run(self):
        status, message = "completed", "执行完成"
        try:
            self.check()
            drive(self.plan, self)
            self.check()
        except Halt as error:
            status, message = "stopped", str(error)
        except Exception as error:
            status = "failed"
            message = {"PERMISSION_DENIED": "权限被拒绝或已急停", "REQUEST_CONFLICT": "笔记已有运行中的任务",
                       "FLOW_REFUSED": "连线已变更", "NOTE_NOT_FOUND": "笔记已移除"}.get(
                           str(error), "执行失败，请检查依赖、节点权限和智能体配置")
        self.update(active=False, status=status, pending=None, message=message)

    def review(self, key, previous):
        self.check(key)
        self.answer.clear()
        pending = dict(kind="step", token=uuid4().hex, input=previous)
        self.update(status="waiting", current=key, pending=pending, message="等待节点确认")
        while not self.answer.wait(.2):
            self.check()
        if self.stop.is_set():
            raise Halt("已停止")
        self.check(key)
        self.update(status="running", pending=None, message="节点已批准")

    def decide(self, token, allow):
        with self.lock:
            pending = self.row["pending"]
            if not pending or token != pending["token"] or self.stop.is_set():
                raise ValueError("REQUEST_CONFLICT")
            if pending["kind"] == "tool":
                rt = self.turns.active(pending["turn"])
                if not rt:
                    raise ValueError("TURN_ALREADY_FINISHED")
                rt.approve(pending["turn"], token, "allow" if allow else "deny")
            else:
                if not allow:
                    self.stop.set()
                self.answer.set()
            self.row.update(pending=None, status="running", message="已提交决定")

    def cancel(self):
        self.stop.set()
        self.answer.set()

    def execute(self, key, previous):
        self.check(key)
        self.budget.consume_api_call(key)
        step = self.plan["steps"][key]
        self.update(current=key, status="running", message="节点执行中", pending=None)
        if step["agent"] == "stub":
            note = self.wb.notes.read(key)
            result = self.wb.flows.adapters["stub"].run_turn(TurnRequest(note_input(note, previous), "graph:" + key, "", ""))
            return result["text"]
        request = dict(note_id=key, agent=step["agent"], confirm=True, idempotency_key=str(uuid4()),
                       prompt=previous or "请执行本笔记的任务。")
        self.check(key)
        row = self.turns.start(request)
        return self.wait_turn(row["turn_id"])

    def wait_turn(self, turn):
        try:
            while True:
                self.check()
                row = self.turns.snapshot(turn)
                if row["status"] == "completed":
                    return row["text"]
                if row["status"] in {"failed", "cancelled", "interrupted"}:
                    raise Halt("智能体任务失败、取消或中断，已停止后续节点")
                pending = row.get("pending")
                if pending:
                    with self.lock:
                        live = self.turns.snapshot(turn).get("pending")
                        if live and live["tool_call_id"] == pending["tool_call_id"]:
                            self.update(status="waiting", message="等待工具审批", pending=dict(
                                kind="tool", turn=turn, token=pending["tool_call_id"], name=pending["name"],
                                description=pending.get("description", "")))
                else:
                    self.update(status="running", pending=None, message="智能体执行中")
                self.stop.wait(.12)
        except Exception:
            rt = self.turns.active(turn)
            if rt:
                try:
                    rt.cancel(turn)
                except ValueError:
                    pass
            raise

    def record(self, key, target, matched, output):
        self.check()
        if len(output) > 64000:
            raise Halt("节点输出超过 64000 字符，已停止传递")
        with self.lock:
            self.row["history"].append(dict(note=key, target=target, matched=matched))
            self.row.update(output=output, pending=None)


class Orchestrator:
    def __init__(self, turns):
        self.turns = turns
        self.lock = RLock()
        self.current: GraphRun | None = None
        self.seen: set[str] = set()
        self.path = turns.wb.root / "orchestration.json"

    def validate(self, plan):
        cyclic = reachable(plan, destinations(self.turns.wb))
        agents = {item["id"] for item in self.turns.catalog() if item["cancel"]} | {"stub"}
        for key, step in plan["steps"].items():
            if step["agent"] not in agents:
                raise ValueError("AGENT_NOT_FOUND")
            self.turns.guard({"note_id": key})
        return cyclic

    def command(self, data):
        with self.lock:
            action = data["action"]
            run = self.current
            if action == "load":
                try:
                    plan = self.turns.wb.records.read(self.path)
                except (FileNotFoundError, ValueError):
                    plan = None
                if plan is not None and not isinstance(plan, dict):
                    raise ValueError("INVALID_ARGUMENT")
                return dict(saved=plan, run=run.snapshot() if run else None)
            if action == "status":
                return dict(run=run.snapshot() if run else None)
            if action in ("cancel", "decide"):
                if not run or run.id != data["id"] or not run.snapshot()["active"]:
                    raise ValueError("REQUEST_CONFLICT")
                if action == "cancel":
                    run.cancel()
                else:
                    run.decide(data["token"], data["allow"])
                return dict(run=run.snapshot())
            if action == "start" and data["request"] in self.seen:
                if run and run.request_id == data["request"] and run.plan == data["plan"]:
                    return dict(run=run.snapshot())
                raise ValueError("REQUEST_CONFLICT")
            if self.turns.closing or run and run.snapshot()["active"]:
                raise ValueError("REQUEST_CONFLICT")
            cyclic = self.validate(data["plan"])
            if action == "save":
                self.turns.wb.records.write(self.path, data["plan"])
                return dict(saved=data["plan"])
            if action != "start" or not data.get("confirm"):
                raise ValueError("APPROVAL_REQUIRED")
            if cyclic and not data.get("cycle"):
                raise ValueError("FLOW_CYCLE")
            self.current = GraphRun(self.turns, data["plan"], data["request"])
            self.seen.add(data["request"])
            self.current.worker.start()
            return dict(run=self.current.snapshot())

    def shutdown(self):
        with self.lock:
            run = self.current
            if run:
                run.cancel()
        if run:
            run.worker.join(timeout=2)
