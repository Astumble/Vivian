"""桌面编排宿主负责工作区守卫、运行预算与恢复，保存的编排不会自动启动。"""
from copy import deepcopy
from hashlib import sha256
import json
from threading import Event, RLock, Thread
import time
from uuid import uuid4

from vivian_agent.application.orchestration import drive, reachable
from vivian_agent.evolution.budget import BudgetLimits, BudgetTracker
from vivian_agent.infrastructure.graph_store import GraphStore
from vivian_agent.workbench.adapters import TurnRequest, note_input
from vivian_agent.bootstrap.graph_checks import check_plan, destinations
from vivian_agent.workbench.journal import Journal


class Halt(Exception):
    pass


def binding(turns, key, step, bundle=None):
    scope = turns.guard({"note_id": key})
    note = turns.wb.notes.read(key)
    inputs = [scope, note_input(note, "")]
    if step["agent"] == "python-script":
        inputs.append(bundle or turns.wb.local_nodes.bundle(key, step))
    if hasattr(turns.wb, "room_binding") and note["meta"]["kind"] in ("hive","tasks","discussion"):
        inputs.append(turns.wb.room_binding(key))
    return sha256(json.dumps(inputs, sort_keys=True).encode()).hexdigest()


class GraphRun:
    """桌面宿主按审批边界分段执行，外部回合仍由 TurnService 管理。"""

    def __init__(self, turns, plan: dict, request_id: str, saved: dict | None = None) -> None:
        """恢复只读进度，未确认的外部调用一律不重发。"""
        self.turns = turns
        self.wb = turns.wb
        self.request_id = request_id
        self.plan = deepcopy(plan)
        self.store = GraphStore(self.wb.root)
        self.lock = RLock()
        self.stop = Event()
        self.worker: Thread | None = None
        self.end = 0.0
        self.revision = 0
        self.remaining = 300.0
        self.ticket = saved.get("ticket") if saved else None
        self.reviewed: str | None = None
        if saved is None:
            self.id = uuid4().hex
            self.bindings = {key: binding(turns, key, step) for key, step in plan["steps"].items()}
            self.row = dict(id=self.id, active=True, status="running", current=plan["entry"], history=[],
                            plan=self.plan, pending=None, message="正在编译流程", output="")
            return
        self.row = saved["row"]
        self.id = self.row["id"]
        self.revision = saved["revision"]
        self.bindings = saved["bindings"]
        self.remaining = saved["remaining"]
        if self.row["active"]:
            if self.awaiting_step():
                self.row["message"] = "已恢复蜂巢等待，请检查复核" if self.ticket else "已恢复待确认步骤，请核对后继续"
            else:
                self.row.update(active=False, status="stopped", pending=None,
                                message="上次运行中断，请核对执行结果，未自动重发")

    def awaiting_step(self) -> bool:
        """节点审批和蜂巢等待可跨进程继续，外部工具仍由原回合处理。"""
        with self.lock:
            return self.row["status"] == "waiting" and (self.row["pending"] or {}).get("kind") in ("step", "room")

    def persist(self, **changes) -> None:
        """提交成功后发布状态，禁止陈旧的审批再次启动。"""
        with self.lock:
            row = dict(self.row, **changes)
            data = dict(row=row, bindings=self.bindings, remaining=self.remaining, ticket=self.ticket)
            self.revision = self.store.write(self.request_id, self.revision, data)
            self.row = row

    def launch(self, resume: str | None = None) -> None:
        """每段只计运行时间。审批期间无驻留工作线程。"""
        with self.lock:
            if resume and self.plan["steps"][resume]["agent"] == "hive-room":
                # 仅在内存中标记忙。磁盘保留审批点，派单前另写可恢复记录。
                self.update(status="running", pending=None, message="核对房间与任务")
            else:
                self.persist(status="running", pending=None, message="正在恢复流程" if resume else "正在编译流程")
            self.end = time.monotonic() + self.remaining
            limits = BudgetLimits.from_dict({"max_api_calls": self.plan["limit"], "max_seconds": 300})
            self.budget = BudgetTracker(limits)
            self.budget.api_calls = len(self.row["history"])
            self.worker = Thread(target=self.run, args=(resume,), daemon=True, name="orchestration")
            self.worker.start()

    def snapshot(self):
        with self.lock:
            return deepcopy(self.row)

    def update(self, **values):
        with self.lock:
            self.row.update(values)

    def check_bundle(self, key, bundle=None):
        if binding(self.turns, key, self.plan["steps"][key], bundle) != self.bindings[key]:
            raise Halt("笔记内容或权限范围已变化，请重新检查流程" if not self.has_scripts()
                       else "脚本、输入、笔记内容或权限范围已变化，请重新检查流程")

    def has_scripts(self):
        return any(step["agent"] == "python-script" for step in self.plan["steps"].values())

    def check(self, key=None):
        if self.stop.is_set() or self.turns.closing or self.wb.flows.stopped():
            raise Halt("已停止")
        if time.monotonic() >= self.end:
            raise Halt("已达到 300 秒上限")
        if key:
            if len(self.row["history"]) >= self.plan["limit"]:
                raise Halt("已达到步骤上限")
            reachable(self.plan, destinations(self.wb))
            self.check_bundle(key)

    def run(self, resume: str | None = None) -> None:
        """先核对输入和授权。检查点连接关闭后才发布审批令牌。"""
        status, message = "completed", "执行完成"
        try:
            self.check(resume)
            if resume is not None:
                for key in self.plan["steps"]:
                    self.check_bundle(key)
                if hasattr(self.wb, "local_nodes"):
                    self.wb.local_nodes.preview(self, resume)
            with self.store.saver() as saver:
                pending = drive(self.plan, self, saver, resume)
            self.check()
            if pending is not None:
                with self.lock:
                    self.check(pending)
                    self.remaining = self.end - time.monotonic()
                    if self.ticket:
                        self.wait_room(pending)
                        return
                    info = dict(kind="step", token=uuid4().hex, input=self.row["output"])
                    if hasattr(self.wb, "local_nodes") and (preview := self.wb.local_nodes.preview(self, pending)):
                        info["preview"] = preview
                    self.persist(status="waiting", current=pending, message="等待节点确认", pending=info)
                    self._approval(pending)
                return
        except Halt as error:
            status, message = "stopped", str(error)
        except Exception as error:
            status = "failed"
            message = {"SCRIPT_INPUT": "数据格式有误，请检查 CSV 列名与列数或 JSON 内容",
                       "SCRIPT_FILE": "请检查脚本或输入的路径、大小及 UTF-8 编码",
                       "SCRIPT_TIMEOUT": "脚本超过 10 秒，已停止",
                       "SCRIPT_RESULT": "脚本须返回有效的 result 对象，结果上限 64000 字符",
                       "ARTIFACT_CHANGED": "上游结果文件已变化或缺失，已停止",
                       "ROOM_CHANGED": "房间任务或复核轮次已变化，请人工核对",
                       "INPUT_TOO_LONG": "蜂巢任务输入超过 4000 字，请先精简",
                       "PERMISSION_DENIED": "权限被拒绝或已急停", "REQUEST_CONFLICT": "笔记已有运行中的任务",
                       "FLOW_REFUSED": "连线已变更", "NOTE_NOT_FOUND": "笔记已移除"}.get(
                           str(error), "执行失败，请检查依赖、节点权限和智能体配置")
            if str(error).startswith("SCRIPT_ERROR:"):
                message = str(error)[13:][:240]
        try:
            self.persist(active=False, status=status, pending=None, message=message)
        except Exception:
            self.update(active=False, status="failed", pending=None, message="运行状态写入失败，请核对执行结果")

    def wait_room(self, key: str) -> None:
        """只把本次房间编号暴露给界面，任务范围与去重标识保存在宿主。"""
        if not self.ticket:
            raise Halt("未找到蜂巢任务")
        self.persist(status="waiting", current=key, message="等待蜂巢复核",
                     pending=dict(kind="room", token=uuid4().hex, room=self.ticket["room"]))

    def room_ready(self, key: str) -> bool:
        """先持久化派单意图，重启时仍能找到同一条事件。"""
        with self.lock:
            self.check(key)
            previous = self.row["output"]
            if self.ticket is None:
                operation = f"{self.id}:{key}:{len(self.row['history'])}"
                token = sha256(operation.encode()).hexdigest()[:32]
                self.ticket = self.wb.room_ticket(key, previous, token)
            self.wait_room(key)
            self.update(status="running", pending=None, message="检查蜂巢复核")
            self.check(key)
            first = not self.ticket["submitted"]
            self.reviewed = self.wb.room_poll(key, previous, self.ticket)
            if first and self.ticket["submitted"]:
                rid = self.ticket["room"]
                Journal(self.wb.root, "room-" + rid, self.id)("workflow", workflow=self.id, room=rid,
                    node=key, task=self.ticket["task"], project=str(self.wb.workspace))
            if self.reviewed is None:
                return False
            self.ticket = None
            self.persist(status="running", pending=None, message="已取得复核结果")
            return True

    def _approval(self, key: str, decision: str = "") -> None:
        name = self.plan["steps"][key]["agent"]
        log = Journal(self.wb.root, key, self.id + "-" + str(len(self.row["history"])))
        if decision:
            log("Approval", name=name, decision=decision, workflow=self.id)
        else:
            log("ApprovalRequested", name=name, workflow=self.id)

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
                self.row.update(pending=None, status="running", message="已提交决定")
            else:
                if pending["kind"] == "step":
                    self._approval(self.row["current"], "allow" if allow else "deny")
                if allow:
                    self.launch(self.row["current"])
                else:
                    self.cancel()

    def cancel(self) -> None:
        """显式取消与关闭窗口分离。没有工作线程时由当前调用落盘。"""
        with self.lock:
            if self.awaiting_step():
                self.persist(active=False, status="stopped", pending=None, message="已停止")
            self.stop.set()

    def execute(self, key, previous):
        self.check(key)
        self.budget.consume_api_call(key)
        step = self.plan["steps"][key]
        self.update(current=key, status="running", message="节点执行中", pending=None)
        if step["agent"] == "hive-room":
            if self.reviewed is None:
                raise Halt("未取得本次复核")
            result, self.reviewed = self.reviewed, None
            return result
        if hasattr(self.wb, "local_nodes") and self.wb.local_nodes.validate(key, step, True):
            return self.wb.local_nodes.execute(self, key, step, previous)
        if step["agent"] == "stub":
            note = self.wb.notes.read(key)
            result = self.wb.flows.adapters["stub"].run_turn(TurnRequest(note_input(note, previous), "graph:" + key, "", ""))
            return result["text"]
        operation = f"{self.id}:{key}:{len(self.row['history'])}"
        token = sha256(operation.encode()).hexdigest()[:32]
        request = dict(note_id=key, agent=step["agent"], confirm=True, idempotency_key=token,
                       prompt=previous or "请执行本笔记的任务。")
        if step.get("session"):
            request["session"] = step["session"]
        self.check(key)
        row = self.turns.start(request)
        Journal(self.wb.root, key, row["turn_id"])("workflow", workflow=self.id, node=key)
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

    def can_retry(self, key, limit):
        return sum(item["note"] == key and item["matched"] for item in self.row["history"]) < limit

    def reject(self, key, output, reason):
        self.record(key, "", False, output)
        raise Halt("校验未通过，未配置返工或已达上限 · " + reason[:320])

    def record(self, key, target, matched, output):
        self.check()
        if len(output) > 64000:
            raise Halt("节点输出超过 64000 字符，已停止传递")
        with self.lock:
            extra = self.wb.local_nodes.record(self, key, output) if hasattr(self.wb, "local_nodes") else {}
            history = [*self.row["history"], dict(note=key, target=target, matched=matched, **extra)]
            self.persist(history=history, output=output, pending=None)


class Orchestrator:
    def __init__(self, turns):
        self.turns = turns
        self.lock = RLock()
        self.current: GraphRun | None = None
        self.store = GraphStore(turns.wb.root)
        self.path = turns.wb.root / "orchestration.json"

    def validate(self, plan, starting=False):
        return check_plan(self.turns, plan, starting)["cyclic"]

    def _current(self) -> GraphRun | None:
        """兼容首次查询前触发的急停。调用方持有宿主锁。"""
        if self.current is None and (saved := self.store.lookup()):
            self.current = GraphRun(self.turns, saved["row"]["plan"], saved["request"], saved)
        return self.current

    def stop_current(self) -> None:
        """全局急停同时作废持久化待办。"""
        with self.lock:
            run = self._current()
            if run and run.snapshot()["active"]:
                run.cancel()

    def command(self, data):
        with self.lock:
            action = data["action"]
            if action == "preflight":
                return check_plan(self.turns, data["plan"], True, collect=True)
            run = self._current()
            if run and run.awaiting_step() and self.turns.wb.flows.stopped():
                run.cancel()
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
                if self.turns.closing or not run or run.id != data["id"] or not run.snapshot()["active"]:
                    raise ValueError("REQUEST_CONFLICT")
                if action == "cancel":
                    run.cancel()
                else:
                    run.decide(data["token"], data["allow"])
                return dict(run=run.snapshot())
            if action == "start" and self.store.lookup(data["request"]):
                if run and run.request_id == data["request"] and run.plan == data["plan"]:
                    return dict(run=run.snapshot())
                raise ValueError("REQUEST_CONFLICT")
            if self.turns.closing or run and run.snapshot()["active"]:
                raise ValueError("REQUEST_CONFLICT")
            cyclic = self.validate(data["plan"], action == "start")
            if action == "save":
                self.turns.wb.records.write(self.path, data["plan"])
                return dict(saved=data["plan"])
            if action != "start" or not data.get("confirm"):
                raise ValueError("APPROVAL_REQUIRED")
            if cyclic and not data.get("cycle"):
                raise ValueError("FLOW_CYCLE")
            created = GraphRun(self.turns, data["plan"], data["request"])
            created.launch()
            self.current = created
            return dict(run=self.current.snapshot())

    def shutdown(self):
        with self.lock:
            run = self.current
            if run and not run.awaiting_step():
                run.cancel()
        if run and run.worker:
            run.worker.join(timeout=2)
