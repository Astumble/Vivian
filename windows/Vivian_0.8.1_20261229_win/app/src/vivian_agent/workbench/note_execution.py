"""笔记与串行链路共用的执行记录格式。"""
import time
from typing import Any
from vivian_agent.workbench import contract


def new_record(kind: str, start: str, runner: str, simulated: bool,
               plan: dict[str, Any], budget: dict[str, Any]) -> dict[str, Any]:
    run_id = "flow-" + time.strftime("%Y%m%d-%H%M%S", time.gmtime()) + "-" + contract.new_note_id()[-8:]
    record: dict[str, Any] = {
        "id": run_id,
        "start": start,
        "chain": list(plan["chain"]),
        "kind": kind,
        "runner": runner,
        "simulated": simulated,
        "max_hops": plan.get("max_hops"),
        "status": "running",
        "stop_reason": "",
        "startedAt": contract.utc_now(),
        "finishedAt": None,
        "hops": [],
        "cost": {"tokens": 0, "usd": None, "input": 0, "output": 0, "cache_read": 0, "cache_write": 0},
        "budget": budget,
        "auto_cycles": plan.get("auto_cycles") or [],
    }
    return record


def make_hop(index: int, node_id: str, title: str, input_text: str, outcome: dict[str, Any],
             started: float, usage: dict[str, Any]) -> dict[str, Any]:
    elapsed_ms = int((time.monotonic() - started) * 1000) or int(outcome.get("elapsed_ms") or 0)
    hop = {
        "index": index,
        "note_id": node_id,
        "title": title,
        "input_chars": len(input_text),
        "input_preview": input_text[:200],
        "output": str(outcome.get("text") or ""),
        "ok": bool(outcome.get("ok")),
        "error": str(outcome.get("error") or ""),
        "elapsed_ms": elapsed_ms,
        "usage": usage,
        "generation": outcome.get("generation"),
    }
    if "tools" in outcome:
        hop["tools"] = outcome["tools"]
    return hop
