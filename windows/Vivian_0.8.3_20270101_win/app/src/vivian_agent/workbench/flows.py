"""
串行数据流：A 的输出作为 B 的输入，一跳一跳跑（R5.1 只支持串行）。

所属层：领域层（workbench）。
上游调用者：workbench/api.py（POST /api/flows/run）。
下游依赖：notes.py / edges.py / zones.py / graph.py、evolution.budget（复用 M4 五条上限）、
          runtime_host 的 /turn（走宿主回合接口，R5.3）。

R2 条款落点：
  R2.1 最大跳数默认 8，超了停并告警；
  R2.2 复用 M4 budget.py：每一跳消费一次 API 调用配额，时长也有上限；
  R2.3 自动边成环 => 默认拒绝执行，必须 confirm_cycle=true 二次确认；
  R2.4 全局急停：state.json 的 stopped=true 时任何链路都起不来、跑一半也会停；
  R2.5 每条链路记录累计 token / 金额（金额来自 provider 上报，缺就标记未知）。

为什么默认走宿主 /turn：
  宿主（18893）有单 serving loop + in-flight 计数 + drain 语义；绕过它自己起模型调用
  会和换版/热加载互相踩（R5.3）。
"""

from __future__ import annotations

from vivian_agent.shared.failures import failure_message

from vivian_agent.config import HOST_URL
from vivian_agent.workbench.flow_execution import execute_chain
from vivian_agent.workbench.note_execution import new_record
import urllib.request
from pathlib import Path
from typing import Any, Callable

from vivian_agent.evolution.budget import BudgetLimits, BudgetTracker
from vivian_agent.shared.errors import FlowRefused, WorkbenchError
from vivian_agent.workbench import contract, graph
from vivian_agent.workbench.edges import EdgeStore
from vivian_agent.workbench.notes import NoteStore
from vivian_agent.workbench.zones import ZoneStore

from vivian_agent.workbench.note_runs import NoteRunMixin
from vivian_agent.workbench.adapters import AgentAdapter, catalog, registered
from vivian_agent.workbench.activity import Activity
from vivian_agent.workbench.request_log import RequestLog
from vivian_agent.workbench.turn_callers import TurnCaller


class FlowRunner(NoteRunMixin):
    """串行链路的规划 + 执行 + 记账（一次 run = 一个 flows/<id>.json 记录）。"""

    def __init__(
        self,
        root: Path,
        workspace: Path,
        notes: NoteStore,
        edges: EdgeStore,
        zones: ZoneStore,
        *,
        host_url: str = HOST_URL,
        turn_caller: TurnCaller | None = None,
        adapters: dict[str, AgentAdapter] | None = None,
    ) -> None:
        """
        参数：
            root: 工作台存储根。
            workspace: 工作区根（仅用于记录）。
            notes/edges/zones: 三份真相的存储。
            host_url: 宿主地址（默认 18893）。
            turn_caller: 注入的回合执行器（测试用假宿主；缺省走 host /turn）。
        """
        self.root = Path(root)
        self.workspace = Path(workspace)
        self.notes = notes
        self.edges = edges
        self.zones = zones
        self.host_url = host_url
        # 调用器签名带 model/provider（M9 阶段 3：每笔记可以有自己的模型）。
        self.adapters = registered(host_url, turn_caller, adapters)
        self.activity = Activity()
        self.records = notes.records
        self.requests = RequestLog(self.root / "requests", self.records)
        self.runs_dir = self.root / "flows"
        self.state_file = self.runs_dir / "state.json"

    # ---------- 状态 ----------
    def ensure(self) -> None:
        """建 flows/ 与 state.json（急停状态要能在重启后保持）。"""
        self.runs_dir.mkdir(parents=True, exist_ok=True)
        if not self.records.exists(self.state_file):
            self.records.write(self.state_file, {"stopped": False, "updatedAt": contract.utc_now()})

    def recover_interrupted(self) -> None:
        """Called only after acquiring the exclusive desktop workspace lock."""
        for path in self._run_files():
            try:
                record = self.records.read(path)
            except ValueError:
                continue
            if record.get("status") == "running":
                record.update(status="interrupted", stop_reason="上次会话中断，请核对已写入的结果。",
                              finishedAt=contract.utc_now())
                self._save(record)

    def stopped(self) -> bool:
        """全局急停是否按下（每次读磁盘：多个进程/浏览器标签共享同一事实）。"""
        try:
            return bool(self.records.read(self.state_file).get("stopped"))
        except FileNotFoundError:
            return False
        except ValueError:
            return True  # 状态文件坏了 => fail-closed，当作已急停

    def set_stopped(self, stopped: bool, *, actor: str = "user") -> dict[str, Any]:
        """按下/恢复全局急停（R2.4）；返回新状态。"""
        self.ensure()
        state = {"stopped": bool(stopped), "updatedAt": contract.utc_now(), "actor": actor}
        self.records.write(self.state_file, state)
        # 等待流程确认时已释放线程。即使立刻解除急停，也不能复活旧审批。
        if stopped and hasattr(self, "turns"):
            self.turns.orchestration.stop_current()
        return state

    # ---------- 读 ----------
    def agent_catalog(self) -> list[dict[str, str]]:
        return catalog(self.adapters) + (self.turns.catalog() if hasattr(self, "turns") else [])

    def deliveries_for(self, note_id: str) -> list[dict[str, Any]]:
        return [{**delivery, "run": run["id"]}
                for run in reversed(self.runs_for(note_id))
                for delivery in run.get("deliveries") or [] if delivery.get("to") == note_id]

    def list_runs(self, limit: int = 20) -> list[dict[str, Any]]:
        """最近的链路记录（新→旧），用于成本可见（R2.5）。"""
        rows: list[dict[str, Any]] = []
        if not self.runs_dir.is_dir():
            return rows
        for file in sorted(self._run_files(), reverse=True)[:limit]:
            try:
                rows.append(self.records.read(file))
            except ValueError:
                continue
        return rows

    def runs_for(self, to: str, since: str = "", limit: int = 20) -> list[dict[str, Any]]:
        """某笔记出现在 chain 里的链路（新→旧）；since 之后结束的才算（ISO 字符串比较）。"""
        rows: list[dict[str, Any]] = []
        for run in self.list_runs(limit=200):
            chain = [str(item) for item in (run.get("chain") or [])]
            if to and to not in chain:
                continue
            stamp = str(run.get("finishedAt") or run.get("startedAt") or "")
            if since and stamp and stamp <= since:
                continue
            rows.append(run)
            if len(rows) >= limit:
                break
        return rows

    def read_run(self, run_id: str) -> dict[str, Any] | None:
        """读单条链路记录（id 必须形如 flow-*，防路径穿越）。"""
        if not run_id.startswith("flow-") or "/" in run_id or ".." in run_id:
            return None
        file = self.runs_dir / f"{run_id}.json"
        if not self.records.exists(file):
            return None
        try:
            return self.records.read(file)
        except ValueError:
            return None

    def totals(self) -> dict[str, Any]:
        """所有记录的累计成本（UI 顶部显示"链路累计 token / 金额"）。"""
        tokens = 0
        usd = 0.0
        unknown = False
        runs = self.list_runs(limit=200)
        for run in runs:
            cost = run.get("cost") or {}
            tokens += int(cost.get("tokens") or 0)
            if cost.get("usd") is None:
                unknown = True
            else:
                usd += float(cost.get("usd") or 0)
        return {"runs": len(runs), "tokens": tokens, "usd": None if unknown else round(usd, 6)}

    # ---------- 规划 ----------
    def plan(self, start: str, *, max_hops: int = contract.DEFAULT_MAX_HOPS) -> dict[str, Any]:
        """规划一条链路，并给出 auto 环告警（R2.1/R2.3）。"""
        edges = self.edges.list()
        node_ids = self.notes.ids()
        if start not in node_ids:
            raise WorkbenchError(f"起点笔记不存在: {start}")
        max_hops = contract.clamp_int(max_hops, 1, contract.DEFAULT_MAX_HOPS, contract.DEFAULT_MAX_HOPS)
        planned = graph.plan_chain(start, edges, max_hops=max_hops)
        cycles = graph.auto_cycles(node_ids, edges)
        return {**planned, "auto_cycles": cycles, "max_hops": max_hops}

    # ---------- 执行 ----------
    def run(
        self,
        start: str,
        *,
        max_hops: int = contract.DEFAULT_MAX_HOPS,
        confirm_cycle: bool = False,
        runner: str = "host",
        input_override: str | None = None,
        input_origin: str = "",
        origin_id: str = "",
    ) -> dict[str, Any]:
        """
        跑一条串行链路（A -> B -> ...），返回完整运行记录。

        参数：
            start: 起点笔记 id。
            max_hops: 最大跳数（默认 8，上限也是 8）。
            confirm_cycle: auto 图有环时的二次确认（R2.3）。
            runner: host（真实宿主 /turn）或 stub（离线演练，不花钱）。
            input_override: 首跳直接用的输入（单笔记对话触发自动流转时是上游输出）。
            input_origin: 首跳输入的上游来源标题；给了就在下游 context.md 里留一笔
                「## 上游 <标题> 的输出」，否则下游只看到 log.md 看不到上下文。

        异常：
            FlowRefused: 急停 / 环未确认 / 无链路等前置拒绝。
        """
        if self.stopped():
            raise FlowRefused("全局急停已按下：先恢复再运行（R2.4）")
        plan = self.plan(start, max_hops=max_hops)
        if plan.get("auto_cycles") and not confirm_cycle:
            raise FlowRefused(f"自动边存在环 {plan['auto_cycles']}：默认禁止 auto（R2.3），需 confirm_cycle=true 二次确认")
        chain: list[str] = list(plan.get("chain") or [])
        if len(chain) < 2 and not input_override:
            raise FlowRefused("链路上没有下游：先画一条 auto 箭头（A -> B）")
        limits = BudgetLimits.from_dict({"max_api_calls": max_hops, "max_seconds": 300, "max_candidates": 100})
        tracker = BudgetTracker(limits)
        adapter = self.adapters[runner]
        simulated = runner == "stub" or getattr(adapter, "simulated", False)
        record = new_record("chain", start, runner, simulated, plan, tracker.to_dict())
        self._save(record)
        try:
            execute_chain(self, record, adapter, tracker, max_hops, input_override, input_origin, origin_id)
            if plan.get("refused") and record["status"] == "ok":
                record["status"] = "max_hops" if "最大跳数" in plan["refused"] else "refused"
                record["stop_reason"] = plan["refused"]
        except Exception as error:  # noqa: BLE001 - 运行记录必须完整落盘后再把错误抛给 API
            record["status"], record["stop_reason"] = "error", failure_message("flow", error)
            raise
        finally:
            record["finishedAt"] = contract.utc_now()
            record["budget"] = tracker.to_dict()
            self._save(record)
        return record

    # ---------- 内部 ----------
    def _save(self, record: dict[str, Any]) -> None:
        """把运行记录原子写盘（flows/<id>.json）。"""
        self.runs_dir.mkdir(parents=True, exist_ok=True)
        self.records.write(self.runs_dir / f"{record['id']}.json", record)
        self.activity.publish(record["id"], record["start"], record["status"], notes=record["chain"])

    def _build_input(self, note: dict[str, Any], previous_output: str) -> str:
        """拼本跳输入：首跳用笔记自己的任务/上下文；后续用"上游输出 + 本笔记任务"。"""
        meta = note["meta"]
        task = note["tabs"].get("task") or ""
        context = note["tabs"].get("context") or ""
        if previous_output:
            return f"# 上游输出（来自链路上一跳）\n\n{previous_output}\n\n# 你的任务（笔记 {meta['id']}：{meta['title']}）\n\n{task}\n\n# 本笔记上下文\n\n{context}"
        return f"# 你的任务（笔记 {meta['id']}：{meta['title']}）\n\n{task}\n\n# 本笔记上下文\n\n{context}"

    def _usage_fields(self, usage: dict[str, Any]) -> dict[str, Any]:
        """把宿主/桩的 usage 规整成统一字段（缺失就是 None，不猜）。"""
        def number(key: str) -> int | None:
            value = usage.get(key)
            try:
                return int(value) if value is not None else None
            except (TypeError, ValueError):
                return None

        return {
            "input_tokens": number("input_tokens"),
            "output_tokens": number("output_tokens"),
            "cache_read_tokens": number("cache_read_tokens"),
            "cache_write_tokens": number("cache_write_tokens"),
            "cost_usd": usage.get("cost_usd"),
        }

    def _add_cost(self, record: dict[str, Any], usage: dict[str, Any]) -> None:
        """累计成本（token 必记；金额未知就保持 None，不写假数）。"""
        cost = record["cost"]
        for key, usage_key in (("input", "input_tokens"), ("output", "output_tokens"), ("cache_read", "cache_read_tokens"), ("cache_write", "cache_write_tokens")):
            value = usage.get(usage_key)
            if value is not None:
                cost[key] += int(value)
        cost["tokens"] = cost["input"] + cost["output"] + cost["cache_read"] + cost["cache_write"]
        if usage.get("cost_usd") is not None:
            cost["usd"] = (cost["usd"] or 0.0) + float(usage["cost_usd"])

    def _log_hop(self, note: dict[str, Any], index: int, hop: dict[str, Any]) -> None:
        """把这一跳写进笔记 log.md（append-only；同时喂给下游 context）—— md 仍是真相。"""
        meta = note["meta"]
        usage = hop["usage"]
        line = (
            f"## [flow {contract.utc_now()}] 第 {index + 1} 跳\n\n"
            f"- 输入 {hop['input_chars']} 字 · 输出 {len(hop['output'])} 字 · {hop['elapsed_ms']} ms\n"
            f"- tokens: in {usage['input_tokens']} / out {usage['output_tokens']} / cache_read {usage['cache_read_tokens']} / cost {usage['cost_usd']}\n\n"
            f"{hop['output']}\n"
        )
        self.notes.append_tab(meta["id"], "log", line)

    def _run_files(self) -> list[Path]:
        return [file for file in self.records.children(self.runs_dir) if file.name.startswith("flow-")]
