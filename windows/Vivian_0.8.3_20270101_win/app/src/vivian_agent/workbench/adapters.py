"""Synchronous, trusted agent adapters used by both note and chain execution."""
from dataclasses import dataclass, replace
from functools import partial
from typing import Any, Mapping, Protocol

from vivian_agent.workbench.journal import observed
from vivian_agent.workbench.turn_callers import TurnCaller, _host_turn, _stub_turn


@dataclass(frozen=True)
class TurnRequest:
    text: str
    session_id: str
    model: str
    provider: str
    directory: str = ""
    run_id: str = ""


class AgentAdapter(Protocol):
    def run_turn(self, request: TurnRequest) -> dict[str, Any]: ...


@dataclass
class CallerAdapter:
    caller: TurnCaller

    def run_turn(self, request: TurnRequest) -> dict[str, Any]:
        return self.caller(request.text, request.session_id, request.model, request.provider)


def registered(host_url: str, caller: TurnCaller | None,
               extensions: Mapping[str, AgentAdapter] | None) -> dict[str, AgentAdapter]:
    adapters = dict(extensions or {})
    adapters["host"] = CallerAdapter(caller or partial(_host_turn, host_url))
    adapters["stub"] = CallerAdapter(_stub_turn)
    return adapters


def catalog(adapters: Mapping[str, AgentAdapter]) -> list[dict[str, str]]:
    choices = [{"id": "host", "label": "真实宿主", "kind": "host"},
               {"id": "stub", "label": "离线演练", "kind": "offline"}]
    if "host" not in adapters:
        choices = [choices[1]]
    for name, adapter in adapters.items():
        if name not in ("host", "stub"):
            label = getattr(adapter, "label", None)
            choices.append({"id": name, "label": label if isinstance(label, str) and label.strip() else name,
                            "kind": "extension"})
    return choices


def note_input(note: dict, prompt: str) -> str:
    meta, tabs = note["meta"], note["tabs"]
    text = f"# 你的任务（笔记 {meta['id']}：{meta['title']}）\n\n{tabs.get('task') or ''}\n\n# 上下文\n\n{tabs.get('context') or ''}"
    return text + (f"\n\n# 用户这次说\n\n{prompt.strip()}" if prompt.strip() else "")


def execute_turn(adapter, request: TurnRequest, zones, meta):
    return observed(adapter, request, zones, meta, lambda: _invoke(adapter, request, zones, meta))


def _invoke(adapter, request, zones, meta):
    directory = getattr(adapter, "tool_directory", None)
    if directory:
        with zones.notes.area_lock:
            return _run_local(adapter, request, zones, meta, directory)
    return adapter.run_turn(request)


def _run_local(adapter, request, zones, meta, directory):
    from vivian_agent.workbench.agent_areas import directory as area_path
    meta = zones.notes.read_meta(meta["id"])
    if directory == "agent_workspace":
        directory = area_path(meta["agent_area"])
    access = zones.enforce(meta, "write_path", path=directory)
    if not access["allowed"]:
        return {"ok": False, "error": "当前方框未授权智能体目录 " + directory}
    return adapter.run_turn(replace(request, directory=directory))

