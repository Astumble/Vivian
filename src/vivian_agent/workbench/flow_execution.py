"""串行链路每跳的预算、交付顺序和执行。"""
import time
from typing import TYPE_CHECKING, Any

from vivian_agent.evolution.budget import BudgetExceeded, BudgetTracker
from vivian_agent.workbench.adapters import AgentAdapter, TurnRequest, execute_turn
from vivian_agent.workbench.note_execution import make_hop

if TYPE_CHECKING:
    from vivian_agent.workbench.flows import FlowRunner


def execute_chain(self: "FlowRunner", record: dict[str, Any], adapter: AgentAdapter,
                  tracker: BudgetTracker, max_hops: int, input_override: str | None,
                  input_origin: str, origin_id: str) -> None:
    chain = record["chain"]
    run_id = record["id"]
    previous_output = ""
    for index, node_id in enumerate(chain):
        if self.stopped():
            record["status"], record["stop_reason"] = "stopped", "全局急停按下，链路中止"
            break
        if index >= max_hops:
            record["status"], record["stop_reason"] = "max_hops", f"达到最大跳数 {max_hops}"
            break
        try:
            tracker.consume_api_call(f"hop {index + 1}/{len(chain)}")
        except BudgetExceeded as error:
            record["status"], record["stop_reason"] = "budget", str(error)
            break
        note = self.notes.read(node_id)
        meta = note["meta"]
        permission = self.zones.enforce(meta, "flow_turn")
        write_permission = self.zones.enforce(meta, "write_note")
        if not permission["allowed"] or not write_permission["allowed"]:
            record["status"] = "denied"
            record["stop_reason"] = f"权限拒绝：{permission['reason'] or write_permission['reason']}"
            break
        # 下游笔记的 context.md 里留下"上游输出"这笔记忆（md 是唯一真相，R3.2）。
        delivered_text = previous_output if index else (input_override if input_origin else "")
        if delivered_text:
            source = chain[index - 1] if index else origin_id
            title = (record["hops"][-1].get("title") or source) if index else input_origin
            self.notes.append_tab(node_id, "context", f"\n## 上游 {title} 的输出\n\n{delivered_text}\n")
            note = self.notes.read(node_id)
            delivery = {"from": source, "title": title, "to": node_id, "index": index}
            record.setdefault("deliveries", []).append(delivery)
            self._save(record)
            self.activity.publish(run_id, node_id, "context.saved", delivery=delivery)
        input_text = input_override if (index == 0 and input_override) else self._build_input(note, previous_output)
        hop = run_hop(self, adapter, meta, index, node_id, input_text)
        record["hops"].append(hop)
        self._add_cost(record, hop["usage"])
        if not hop["ok"]:
            record["status"], record["stop_reason"] = "error", f"第 {index + 1} 跳失败：{hop['error']}"
            break
        self._log_hop(note, index, hop)
        previous_output = hop["output"]
        record["budget"] = tracker.to_dict()
        self._save(record)  # 每跳落盘：急停/浏览器刷新都能看到真实进度
    else:
        record["status"] = "ok"


def run_hop(self: "FlowRunner", adapter: AgentAdapter, meta: dict[str, Any], index: int,
            node_id: str, input_text: str) -> dict[str, Any]:
    started = time.monotonic()
    outcome = execute_turn(adapter, TurnRequest(
        input_text,
        f"wb:{node_id}",
        str(meta.get("model") or ""),
        str(meta.get("provider") or ""),
    ), self.zones, meta)
    usage = self._usage_fields(outcome.get("usage") or {})
    return make_hop(index, node_id, meta["title"], input_text, outcome, started, usage)
