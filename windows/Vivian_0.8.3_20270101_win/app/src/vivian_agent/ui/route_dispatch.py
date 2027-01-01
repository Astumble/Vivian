"""工作台的笔记、连线和文件路由，保持原 HTTP 结果。"""
import re
from typing import Any
from urllib.parse import parse_qs

_NOTE_RE = re.compile(r"^/api/notes/([A-Za-z0-9-]+)$")
_NOTE_ASSIGN_RE = re.compile(r"^/api/notes/([A-Za-z0-9-]+)/assign$")
_NOTE_RUN_RE = re.compile(r"^/api/notes/([A-Za-z0-9-]+)/run$")
_NOTE_OUTGOING_RE = re.compile(r"^/api/notes/([A-Za-z0-9-]+)/outgoing$")
_NOTE_COPY_RE = re.compile(r"^/api/notes/([A-Za-z0-9-]+)/duplicate$")
_NOTE_MODEL_RE = re.compile(r"^/api/notes/([A-Za-z0-9-]+)/model$")
_ZONE_WORKSPACE_RE = re.compile(r"^/api/zones/([a-z0-9-]+)/workspace$")
_EDGE_RE = re.compile(r"^/api/edges/([A-Za-z0-9>.-]+)$")
_ZONE_RE = re.compile(r"^/api/zones/([a-z0-9-]+)$")
_ZONE_MEMBERS_RE = re.compile(r"^/api/zones/([a-z0-9-]+)/members$")
_FLOW_RE = re.compile(r"^/api/flows/([A-Za-z0-9-]+)$")


def _query(path: str) -> dict[str, str]:
    """解析 URL 查询串（文件树用 ?path=...）；同名参数取第一个。"""
    raw = path.split("?", 1)[1] if "?" in path else ""
    parsed = parse_qs(raw)
    return {key: values[0] for key, values in parsed.items() if values}


def get_resource(workbench: Any, clean: str, path: str) -> dict[str, Any]:
    if clean == "/api/notes":
        ids = _query(path).get("windows")
        if ids is not None:
            from vivian_agent.workbench.window_metadata import window_metadata
            return window_metadata(workbench.notes, ids.split(","))
        return workbench.list_notes()
    if clean == "/api/edges":
        return workbench.list_edges()
    if clean == "/api/zones":
        return workbench.list_zones()
    if clean == "/api/graph":
        return workbench.graph()
    if clean == "/api/flows":
        query = _query(path)
        return workbench.list_flows(to=query.get("to", ""), since=query.get("since", ""))
    if clean == "/api/flows/deliveries":
        note_id = _query(path).get("to", "")
        if not note_id:
            return {"ok": False, "error": "请指定下游笔记"}
        return {"ok": True, "deliveries": workbench.flows.deliveries_for(note_id)}
    if clean == "/api/ui/edge-visibility":
        # M13 阶段 1：连线一键隐藏的持久化状态（默认 visible=true）
        return workbench.edge_visibility()
    if clean == "/api/ui/flow-layout":
        from vivian_agent.workbench.flow_layout import layout
        return layout(workbench)
    if clean == "/api/ui/sidebars":
        from vivian_agent.workbench.sidebar_state import preferences
        return {"ok": True, "settings": preferences(workbench.root, records=workbench.records)}
    if clean == "/api/files":
        # 项目文件树（只读）：A1 决策，工作区文件只浏览不写。
        return workbench.list_files(_query(path))
    if clean == "/api/files/content":
        return workbench.read_file(_query(path))
    match = _NOTE_RE.match(clean)
    if match:
        data = workbench.read_note(match.group(1))
        if data["ok"] and _query(path).get("view") == "editor":
            data.update(zones=workbench.zones.list(), agents=workbench.flows.agent_catalog())
        return data
    match = _NOTE_OUTGOING_RE.match(clean)
    if match:
        return workbench.outgoing(match.group(1))
    match = _FLOW_RE.match(clean)
    if match:
        run = workbench.flows.read_run(match.group(1))
        return {"ok": True, "run": run} if run else {"ok": False, "error": "链路记录不存在"}
    return {"ok": False, "error": f"not found: {clean}"}


def post_resource(workbench: Any, clean: str, payload: dict[str, Any]) -> dict[str, Any]:
    if clean == "/api/notes":
        return workbench.create_note(payload)
    if clean == "/api/ui/flow-layout":
        from vivian_agent.workbench.flow_layout import layout
        return layout(workbench, payload)
    if clean in ("/api/areas/preview", "/api/areas/apply"):
        from vivian_agent.workbench.agent_areas import areas
        return areas(workbench, payload, apply=clean.endswith("/apply"))
    if clean == "/api/files/folders":
        from vivian_agent.workbench.project_folders import create_folder
        return create_folder(workbench.workspace, payload)
    if clean == "/api/files/rename":
        from vivian_agent.workbench.tree_rename import rename_item
        return rename_item(workbench, payload)
    if clean == "/api/ui/sidebars":
        from vivian_agent.workbench.sidebar_state import save
        return {"ok": True, "settings": save(workbench.root, payload, workbench.records)}
    match = _NOTE_COPY_RE.match(clean)
    if match:
        from vivian_agent.workbench.project_folders import duplicate_note
        return duplicate_note(workbench, match.group(1))
    if clean == "/api/edges":
        return workbench.create_edge(payload)
    if clean == "/api/zones":
        return workbench.create_zone(payload)
    if clean == "/api/graph/rebuild":
        return workbench.graph()
    if clean == "/api/capability/check":
        return workbench.check_capability(payload)
    if clean == "/api/capability/approve":
        return workbench.approve(payload)
    if clean == "/api/flows/plan":
        return workbench.plan_flow(payload)
    if clean == "/api/flows/run":
        return workbench.run_flow(payload)
    if clean == "/api/flows/stop":
        return workbench.stop_flow(payload)
    if clean == "/api/ui/edge-visibility":
        # M13 阶段 1：写连线可见性（原子落盘 ui-state.json）
        return workbench.set_edge_visibility(payload)
    match = _NOTE_ASSIGN_RE.match(clean)
    if match:
        return workbench.assign_note(match.group(1), payload)
    match = _NOTE_RUN_RE.match(clean)
    if match:
        return workbench.run_note(match.group(1), payload)
    match = _NOTE_MODEL_RE.match(clean)
    if match:
        return workbench.set_note_model(match.group(1), payload)
    match = _ZONE_WORKSPACE_RE.match(clean)
    if match:
        return workbench.create_workspace_node(match.group(1), payload)
    match = _ZONE_MEMBERS_RE.match(clean)
    if match:
        return workbench.set_zone_members(match.group(1), payload)
    return {"ok": False, "error": f"not found: {clean}"}
