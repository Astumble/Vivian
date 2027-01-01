"""将 API 操作绑定至当前工作区。所有适配器复用现有权限与执行路径。"""
from vivian_agent.application.resources import ResourceFailure, ResourceService
from vivian_agent.workbench.agent_areas import areas
from vivian_agent.workbench.flow_layout import layout
from vivian_agent.workbench.project_folders import create_folder, duplicate_note
from vivian_agent.workbench.tree_rename import rename_item
from vivian_agent.workbench.sidebar_state import preferences, save
from vivian_agent.workbench.window_metadata import window_metadata


def list_notes(wb, query):
    """桌面轮询只读指定窗口的元数据。"""
    if query.get("windows"):
        return window_metadata(wb.notes, query["windows"].split(","))
    return wb.list_notes()


def read_note(wb, key, query):
    result = wb.read_note(key)
    if not result["ok"]:
        raise ResourceFailure("NOTE_NOT_FOUND", "笔记不存在")
    if query.get("view") == "editor":
        result.update(zones=wb.zones.list(), agents=wb.flows.agent_catalog())
    return result


def read_flow(wb, key):
    record = wb.flows.read_run(key)
    if record is None:
        raise ResourceFailure("NOT_FOUND", "链路记录不存在")
    return {"ok": True, "run": record}


def providers(service):
    data = service.providers()
    if not data["ok"]:
        raise ResourceFailure("AGENT_UNAVAILABLE", "没有可用的模型配置")
    return {"ok": True, "providers": data["providers"], "default": data["default"]}


def resources(service) -> ResourceService:
    wb = service.workbench
    return ResourceService({
        "workspace": lambda k, d: dict(ok=True, count=wb.notes.count(), limit=wb.notes.limit,
                                        stopped=wb.flows.stopped()),
        "listNotes": lambda k, d: list_notes(wb, d),
        "createNote": lambda k, d: wb.create_note(d),
        "readNote": lambda k, d: read_note(wb, k, d),
        "patchNote": wb.patch_note,
        "deleteNote": lambda k, d: wb.delete_note(k),
        "duplicateNote": lambda k, d: duplicate_note(wb, k),
        "assignNote": wb.assign_note,
        "outgoing": lambda k, d: wb.outgoing(k),
        "runNote": wb.run_note,
        "setNoteModel": wb.set_note_model,
        "listEdges": lambda k, d: wb.list_edges(),
        "createEdge": lambda k, d: wb.create_edge(d),
        "updateEdge": wb.update_edge,
        "deleteEdge": lambda k, d: wb.delete_edge(k),
        "listZones": lambda k, d: wb.list_zones(),
        "createZone": lambda k, d: wb.create_zone(d),
        "updateZone": wb.update_zone,
        "setMembers": wb.set_zone_members,
        "workspaceNode": wb.create_workspace_node,
        "checkCapability": lambda k, d: wb.check_capability(d),
        "approveCapability": lambda k, d: wb.approve(d),
        "files": lambda k, d: wb.list_files(d),
        "readFile": lambda k, d: wb.read_file(d),
        "createFolder": lambda k, d: create_folder(wb.workspace, d),
        "renameItem": lambda k, d: rename_item(wb, d),
        "previewArea": lambda k, d: areas(wb, d),
        "applyArea": lambda k, d: areas(wb, d, apply=True),
        "graph": lambda k, d: wb.graph(),
        "rebuildGraph": lambda k, d: wb.graph(),
        "listFlows": lambda k, d: wb.list_flows(d.get("to", ""), d.get("since", "")),
        "deliveries": lambda k, d: dict(ok=True, deliveries=wb.flows.deliveries_for(d["to"])),
        "readFlow": lambda k, d: read_flow(wb, k),
        "planFlow": lambda k, d: wb.plan_flow(d),
        "runFlow": lambda k, d: wb.run_flow(d),
        "stopFlow": lambda k, d: wb.stop_flow(d),
        "activity": lambda k, d: wb.flows.activity.changes(int(d.get("after", "-1"))),
        "edgeVisibility": lambda k, d: wb.edge_visibility(),
        "setEdgeVisibility": lambda k, d: wb.set_edge_visibility(d),
        "flowLayout": lambda k, d: layout(wb),
        "saveLayout": lambda k, d: layout(wb, d),
        "sidebars": lambda k, d: dict(ok=True, settings=preferences(wb.root, records=wb.records)),
        "saveSidebars": lambda k, d: dict(ok=True, settings=save(wb.root, d, wb.records)),
        "providers": lambda k, d: providers(service),
        "usage": lambda k, d: service.usage(),
    })
