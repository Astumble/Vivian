"""
单笔记回合（M8 A1/B2）：一个笔记 = 一个 agent 对话窗口，对话写回 log.md。

所属层：领域层（workbench）。
上游调用者：api.py 的 run_note（HTTP 门面）。
下游依赖：turn_callers（真实/演练）、notes.append_tab（md 是唯一真相）。

为什么做成 mixin 而不是写进 FlowRunner：
  flows.py 的职责是"串行链路"；单笔记对话是另一件事，拆开后两边都 <=400 行（R1）。
"""

from __future__ import annotations

from vivian_agent.shared.failures import failure_payload

import time
from typing import Any

from vivian_agent.workbench import contract
from vivian_agent.workbench.adapters import TurnRequest, note_input, execute_turn
from vivian_agent.workbench.note_execution import make_hop, new_record


class NoteRunMixin:
    """给 FlowRunner 增加"单笔记回合"能力（复用其 notes/记账/落盘方法）。"""

    def run_note(
        self,
        note_id: str,
        *,
        prompt: str = "",
        runner: str = "host",
    ) -> dict[str, Any]:
        """
        对单个笔记跑一个真实回合（对话/执行），并把对话写回 log.md（md 是唯一真相）。

        参数：
            note_id: 目标笔记。
            prompt: 用户这次说的话（可为空 = 只按 task/context 执行一次）。
            runner: host（宿主 /turn）或 stub（离线演练，不花钱）。

        返回：
            {ok, text, usage, elapsed_ms, run, simulated}

        说明：
            隐私闸门在 api 层（confirm=false 直接返回 needs_confirm，不调用本方法）。
        """
        note = self.notes.read(note_id)
        meta = note["meta"]
        adapter = self.adapters[runner]
        simulated = runner == "stub" or getattr(adapter, "simulated", False)
        input_text = note_input(note, prompt)
        model = str(meta.get("model") or "")
        provider = str(meta.get("provider") or "")
        started = time.monotonic()
        plan = {"chain": [note_id], "max_hops": 1}
        budget = {"limits": {"max_api_calls": 1, "max_seconds": 300}, "used": {"api_calls": 1}}
        record = new_record("note", note_id, runner, simulated, plan, budget)
        self._save(record)
        try:
            request = TurnRequest(input_text, f"note:{note_id}", model, provider, run_id=record["id"])
            outcome = execute_turn(adapter, request, self.zones, meta)
        except Exception as error:
            outcome = failure_payload("note", error)
        usage = self._usage_fields(outcome.get("usage") or {})
        hop = make_hop(0, note_id, meta["title"], input_text, outcome, started, usage)
        record.update(status="ok" if hop["ok"] else "error", stop_reason=hop["error"],
                      finishedAt=contract.utc_now(), hops=[hop])
        self._add_cost(record, usage)
        if outcome.get("ok"):
            model = outcome.get("model", model)
            provider = outcome.get("provider", provider)
            self._append_dialogue(note_id, prompt, simulated, model, provider, hop, record["id"])
        self._save(record)
        return {
            "ok": bool(outcome.get("ok")),
            "text": hop["output"],
            "usage": usage,
            "elapsed_ms": hop["elapsed_ms"],
            "run": record,
            "simulated": simulated,
            "error": hop["error"],
            # 这一回合实际请求的模型（空=宿主默认）：前端聊天记录据此显示"这条是谁答的"。
            "model": model,
            "provider": provider,
        }

    def _append_dialogue(self, note_id, prompt, simulated, model, provider, hop, run_id):
        usage = hop["usage"]
        elapsed_ms = hop["elapsed_ms"]
        spoken = prompt.strip() or "（按任务/上下文执行）"
        label = f"{provider}/{model}" if model else "宿主默认"
        if hop.get("tools"):
            label += " · " + " → ".join(hop["tools"])
        self.notes.append_tab(
            note_id,
            "log",
            f"## [对话 {contract.utc_now()}] {'离线演练' if simulated else '真实回合'} · #{run_id}\n\n"
            f"**用户**：{spoken}\n\n**agent**：{hop['output']}\n\n"
            f"- 模型: {label}\n"
            f"- tokens: in {usage['input_tokens']} / out {usage['output_tokens']} / cost {usage['cost_usd']} / {elapsed_ms} ms\n",
        )

    def auto_next(self, note_id: str) -> str | None:
        """返回唯一的 auto 下游笔记 id；没有或分叉时返回 None（分叉由 run 的规划拒绝）。"""
        targets = [edge for edge in self.edges.list() if edge.get("from") == note_id and edge.get("mode") == "auto"]
        return str(targets[0]["to"]) if len(targets) == 1 else None
