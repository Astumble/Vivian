"""Compatibility bridge for the synchronous host."""
from functools import partial

from vivian_agent.workbench.adapters import TurnRequest, note_input


def register_bridges(service):
    service.register("raven-turn", "Raven · 单回合（不能中断）", partial(host, service.wb), False)


def host(wb, job, request):
    """仅在得到明确确认后调用宿主。上游只支持整轮响应。"""
    note = wb.notes.read(request["note_id"])
    meta = note["meta"]
    req = TurnRequest(note_input(note, request["prompt"]), "note:" + meta["id"],
                      meta.get("model", ""), meta.get("provider", ""))
    result = wb.flows.adapters["host"].run_turn(req)
    if not result["ok"]:
        raise RuntimeError()
    job.emit("TextDelta", text=result["text"])
