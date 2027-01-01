"""
工作台服务门面：把 HTTP 请求变成"校验 -> 权限 -> 存储"的编排，全部返回 JSON 形状的 dict。

所属层：应用层（workbench.api）。
上游调用者：vivian_agent/service.py（LocalService.workbench）、ui/routes.py。
下游依赖：notes.py / edges.py / zones.py / graph.py / flows.py / contract.py。

设计原则（与 M6 service 一致）：
  1. 业务失败返回 {ok:false,...}，HTTP 层不需要区分两层错误；
  2. 权限校验只在服务端做（R1.4/R1.5）；本层**不读**任何 UI 传来的 approve 字段来判断权限；
  3. 每个写操作的结果都带上被改动的对象，前端可以直接渲染，不必二次拉取。
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from vivian_agent.workbench.transactions import atomic_action
from vivian_agent.infrastructure.recovery import open_repository
from vivian_agent.shared.failures import failure_message
from vivian_agent.shared.errors import FlowRefused, WorkbenchError
from vivian_agent.workbench import contract, files as files_mod, graph as graph_mod
from vivian_agent.workbench.edges import DuplicateEdge, EdgeStore
from vivian_agent.workbench.records import Records
from vivian_agent.ports.storage import WorkspaceRepository
from vivian_agent.workbench.flows import FlowRunner
from vivian_agent.workbench.note_actions import WorkbenchActionsMixin
from vivian_agent.workbench.notes import NoteStore
from vivian_agent.workbench.zones import ZoneStore

from vivian_agent.config import HOST_URL as HOST_URL_DEFAULT, WORKBENCH_DIR


class WorkbenchService(WorkbenchActionsMixin):
    """工作台的 HTTP 门面（一个进程一个实例；所有状态都在磁盘上）。"""

    def __init__(self, workspace: Path, *, host_url: str = HOST_URL_DEFAULT, adapters=None,
                 note_limit=contract.MAX_NOTES, repository: WorkspaceRepository | None = None,
                 memory_registry=None) -> None:
        """
        参数：
            workspace: 工作区根（.fusion-workbench 就放在它下面）。
            host_url: 宿主地址（数据流走宿主 /turn，R5.3）。
        """
        self.memory_registry = memory_registry
        self.workspace = Path(workspace).resolve()
        self.root = self.workspace / WORKBENCH_DIR
        self.records = Records(self.root, open_repository(self.root, repository))
        self.notes = NoteStore(self.root, note_limit, records=self.records)
        self.edges = EdgeStore(self.root, records=self.records)
        self.zones = ZoneStore(self.root, self.workspace, self.notes)
        self.flows = FlowRunner(self.root, self.workspace, self.notes, self.edges, self.zones, host_url=host_url, adapters=adapters)
        self.notes.ensure()
        self.edges.ensure()
        self.zones.ensure()
        self.flows.ensure()
        from vivian_agent.bootstrap.turns import TurnService
        self.flows.turns = self.turns = TurnService(self)

    # ---------- 笔记 ----------
    def list_notes(self) -> dict[str, Any]:
        """笔记列表 + 方框 + 箭头（工作台首屏一次取齐，减少往返）。"""
        return {
            "ok": True,
            "notes": self.notes.list_notes(),
            "zones": self.zones.list(),
            "edges": self.edges.list(),
            "agents": self.flows.agent_catalog(),
            "limit": self.notes.limit,
            "count": self.notes.count(),
        }

    def list_files(self, payload: dict[str, Any]) -> dict[str, Any]:
        """项目文件树（只读）：列工作区目录，供主窗口左侧「项目文件」区使用。"""
        try:
            return files_mod.list_directory(self.workspace, str(payload.get("path") or ""))
        except WorkbenchError as error:
            return {"ok": False, "error": str(error)}

    def outgoing(self, note_id: str) -> dict[str, Any]:
        edges = []
        for edge in self.edges.list():
            if edge["from"] != note_id:
                continue
            try:
                title = self.notes.read_meta(edge["to"])["title"]
            except (WorkbenchError, OSError, ValueError):
                title = edge["to"]
            edges.append({**edge, "target_title": title})
        return {"ok": True, "edges": edges}

    def read_file(self, payload: dict[str, Any]) -> dict[str, Any]:
        """项目文件预览（只读）：读工作区文本文件，供主窗口右侧只读预览使用。"""
        try:
            return files_mod.read_text(self.workspace, str(payload.get("path") or ""))
        except WorkbenchError as error:
            return {"ok": False, "error": str(error)}

    @atomic_action
    def create_note(self, payload: dict[str, Any]) -> dict[str, Any]:
        """新建笔记（Ctrl+N / 顶部 + / 空白双击最终都打到这里）。"""
        try:
            folder = ""
            if "folder" in payload:
                from vivian_agent.workbench.project_folders import note_folder
                if payload.get("kind", "note") not in ("note", "chat", "script"):
                    return {"ok": False, "error": "只能为笔记、会话或脚本指定文件夹"}
                folder = note_folder(self.workspace, payload["folder"])
            note = self.notes.create(
                title=str(payload.get("title") or ""),
                kind=payload.get("kind", "note"),
                folder=folder,
                layout=payload.get("layout"),
                zone_id=str(payload.get("zone_id") or contract.DEFAULT_ZONE_ID),
                model=str(payload.get("model") or ""),
                provider=str(payload.get("provider") or ""),
            )
        except WorkbenchError as error:
            return {"ok": False, "error": str(error)}
        # 新笔记必须真实属于某个方框（不变式 1：未知 zone = readonly）。
        try:
            zone_id = str(payload.get("zone_id") or contract.DEFAULT_ZONE_ID)
            self.zones.set_members(zone_id, list((self.zones.get(zone_id) or {}).get("members") or []) + [note["meta"]["id"]], actor="user")
            note = self.notes.read(note["meta"]["id"])
        except Exception as error:  # noqa: BLE001 - 建笔记已成功，挂方框失败要如实说
            return {"ok": False, "error": failure_message("assign", error), "note": note}
        return {"ok": True, "note": note, "zones": self.zones.list()}

    def read_note(self, note_id: str) -> dict[str, Any]:
        """读一个笔记（meta + 三页签 md + 所属方框 + 权限）。"""
        try:
            note = self.notes.read(note_id)
        except WorkbenchError as error:
            return {"ok": False, "error": str(error)}
        zone = self.zones.resolve(note["meta"])
        return {"ok": True, "note": note, "zone": zone}

    @atomic_action
    def patch_note(self, note_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        """
        更新笔记：内容字段走权限校验；布局/显隐/模型属于 UI 状态，不受 zone 限制。

        为什么布局不校验权限（R1.2）：拖动笔记只改 meta.layout，**永远不会改 zone_id**；
        权限绑笔记 ID，不绑屏幕坐标。
        """
        with self.notes.write_lock:
            return self._patch_locked(note_id, payload)

    def _patch_locked(self, note_id, payload):
        try:
            note = self.notes.read(note_id)
        except WorkbenchError as error:
            return {"ok": False, "error": str(error)}
        meta = note["meta"]
        for key in ("task", "context"):
            if key in payload and "base_text" in payload and note["tabs"][key] != payload["base_text"]:
                return {"ok": False, "conflict": True, "error": "磁盘内容已更新，草稿已保留。请核对后保存。"}
        content_keys = [key for key in ("task", "context", "append_log") if key in payload]
        if "title" in payload:
            content_keys.append("title")
        permission = self.zones.enforce(meta, "write_note")
        if content_keys and not permission["allowed"]:
            return {"ok": False, "denied": True, "error": permission["reason"], "permission": permission}
        try:
            meta_patch = {key: payload[key] for key in ("title", "model", "provider", "visibility", "pinned", "hidden", "layout", "color") if key in payload}
            if "folder" in payload:
                from vivian_agent.workbench.project_folders import note_folder
                if meta["kind"] not in ("note", "chat", "script"):
                    return {"ok": False, "error": "只能移动笔记、对话或脚本文件"}
                meta_patch["folder"] = note_folder(self.workspace, payload["folder"])
            if "task" in payload:
                self.notes.write_tab(note_id, "task", str(payload.get("task") or ""))
            if "context" in payload:
                self.notes.write_tab(note_id, "context", str(payload.get("context") or ""))
            if "append_log" in payload:
                self.notes.append_tab(note_id, "log", str(payload.get("append_log") or ""))
            if "zone_id" in payload and str(payload["zone_id"]) != meta["zone_id"]:
                self.zones.assign(note_id, str(payload["zone_id"]), actor="user", reason="patch-note")
            if meta_patch:
                self.notes.update_meta(note_id, meta_patch)
        except WorkbenchError as error:
            return {"ok": False, "error": str(error)}
        updated = self.notes.read(note_id)
        return {"ok": True, "note": updated, "zone": self.zones.resolve(updated["meta"]), "permission": permission}

    @atomic_action
    def delete_note(self, note_id: str) -> dict[str, Any]:
        """删除笔记：先清箭头和方框成员（不留悬空引用），再删真实目录。"""
        try:
            meta = self.notes.delete(note_id)
        except WorkbenchError as error:
            return {"ok": False, "error": str(error)}
        removed_edges = self.edges.remove_for_note(note_id)
        self.zones.detach_note(note_id)
        return {"ok": True, "deleted": meta, "removed_edges": removed_edges}

    @atomic_action
    def update_zone(self, zone_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        """改方框档位/名称/路径（显式操作 + 记账，R1.6）。"""
        try:
            zone = self.zones.update(zone_id, payload, actor="user")
        except WorkbenchError as error:
            return {"ok": False, "error": str(error)}
        return {"ok": True, "zone": zone, "zones": self.zones.list()}

    @atomic_action
    def set_zone_members(self, zone_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        """显式设置方框成员（成员变更唯一入口；拖动笔记不会调用它）。"""
        try:
            zone = self.zones.set_members(zone_id, [str(item) for item in payload.get("members") or []], actor="user")
        except WorkbenchError as error:
            return {"ok": False, "error": str(error)}
        return {"ok": True, "zone": zone, "zones": self.zones.list()}

    @atomic_action
    def assign_note(self, note_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        """把单个笔记改挂方框（显式操作 + 记账）。"""
        try:
            meta = self.zones.assign(note_id, str(payload.get("zone_id") or ""), actor="user", reason=str(payload.get("reason") or ""))
        except WorkbenchError as error:
            return {"ok": False, "error": str(error)}
        return {"ok": True, "note": meta, "zones": self.zones.list()}

    def check_capability(self, payload: dict[str, Any]) -> dict[str, Any]:
        """服务端权限校验探针（验证报告/权限面板用；enforce 与真实写路径是同一个函数）。"""
        try:
            note = self.notes.read(str(payload.get("note_id") or ""))
        except WorkbenchError as error:
            return {"ok": False, "error": str(error)}
        action = str(payload.get("action") or "read")
        result = self.zones.enforce(note["meta"], action, path=payload.get("path"))
        return {"ok": True, "permission": result, "zone": self.zones.resolve(note["meta"])}

    @atomic_action
    def approve(self, payload: dict[str, Any]) -> dict[str, Any]:
        """服务端写一条 danger 审批记录（R1.5：不接受 UI 传的"已批准"参数）。"""
        try:
            record = self.zones.approve(str(payload.get("zone_id") or ""), str(payload.get("action") or "exec"), path=str(payload.get("path") or ""), actor="user")
        except WorkbenchError as error:
            return {"ok": False, "error": str(error)}
        return {"ok": True, "approval": record}


    def list_edges(self) -> dict[str, Any]:
        """全部箭头 + auto 环告警（R2.3 的 UI 提示也靠它）。"""
        note_ids = self.notes.ids()
        return {"ok": True, "edges": self.edges.list(), "auto_cycles": graph_mod.auto_cycles(note_ids, self.edges.list())}

    @atomic_action
    def create_edge(self, payload: dict[str, Any]) -> dict[str, Any]:
        """
        建箭头；auto 边如果造成环，默认拒绝并返回 needs_cycle_confirm（R2.3），
        只有显式 confirm_cycle=true 才放行（页面会弹二次确认）。
        """
        note_ids = set(self.notes.ids())
        try:
            edge = contract.normalize_edge(payload, note_ids)
            cycles = graph_mod.auto_cycles(list(note_ids), self.edges.list() + ([edge] if edge["mode"] == "auto" else []))
            if cycles and edge["mode"] == "auto" and not payload.get("confirm_cycle"):
                return {
                    "ok": False,
                    "needs_cycle_confirm": True,
                    "cycle": cycles,
                    "error": f"这条 auto 箭头会形成环 {cycles}（R2.3 默认禁止）：需要二次确认",
                }
            edge = self.edges.add(payload, note_ids)
        except DuplicateEdge as error:
            return {"ok": False, "error": str(error), "duplicate": True}
        except WorkbenchError as error:
            return {"ok": False, "error": str(error)}
        return {"ok": True, "edge": edge, "auto_cycles": graph_mod.auto_cycles(list(note_ids), self.edges.list())}

    @atomic_action
    def update_edge(self, edge_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        """改箭头的 mode/direction/hidden/maxHops（auto 改出环同样要二次确认）。"""
        note_ids = self.notes.ids()
        try:
            if payload.get("mode") == "auto":
                candidate = [item for item in self.edges.list() if item.get("id") == edge_id]
                if candidate:
                    trial = {**candidate[0], **payload}
                    cycles = graph_mod.auto_cycles(note_ids, [item for item in self.edges.list() if item.get("id") != edge_id] + [trial])
                    if cycles and not payload.get("confirm_cycle"):
                        return {"ok": False, "needs_cycle_confirm": True, "cycle": cycles, "error": f"改成 auto 会形成环 {cycles}"}
            edge = self.edges.update(edge_id, payload)
        except WorkbenchError as error:
            return {"ok": False, "error": str(error)}
        return {"ok": True, "edge": edge}

    @atomic_action
    def delete_edge(self, edge_id: str) -> dict[str, Any]:
        """删箭头。"""
        return {"ok": True, "removed": self.edges.remove(edge_id)}

    # ---------- 方框 / 权限 ----------
    def list_zones(self) -> dict[str, Any]:
        """方框列表 + 台账（权限面板用）。"""
        return {"ok": True, "zones": self.zones.list(), "ledger": self.zones.ledger(80)}

    @atomic_action
    def create_zone(self, payload: dict[str, Any]) -> dict[str, Any]:
        """新建方框；带上 members 时把选中的笔记显式挂进去（拖选后立即生效的唯一路径）。"""
        try:
            zone = self.zones.create(payload, actor="user")
            members = [str(item) for item in payload.get("members") or []]
            if members:
                zone = self.zones.set_members(zone["id"], members, actor="user")
        except WorkbenchError as error:
            return {"ok": False, "error": str(error)}
        return {"ok": True, "zone": zone, "zones": self.zones.list()}

    # ---------- 图 ----------
    def graph(self) -> dict[str, Any]:
        """由三份真相重建 graph.json 并返回（删掉 graph.json 也能立刻回来，R3.4）。"""
        notes = self.notes.list_notes()
        payload = graph_mod.build_graph(notes, self.edges.list(), self.zones.list())
        self._write_graph(payload)
        return {"ok": True, "graph": payload, "source": "rebuilt-from-truth"}

    def _write_graph(self, payload: dict[str, Any]) -> None:
        """把汇总索引写盘（可重建，不作为真相）。"""
        self.records.write(self.root / "graph.json", payload)

    # ---------- 数据流 ----------
    def plan_flow(self, payload: dict[str, Any]) -> dict[str, Any]:
        """只规划不执行（UI 先给用户看链路和环告警）。"""
        try:
            plan = self.flows.plan(str(payload.get("start") or ""), max_hops=contract.clamp_int(payload.get("max_hops"), 1, 8, 8))
        except WorkbenchError as error:
            return {"ok": False, "error": str(error)}
        return {"ok": True, "plan": plan, "stopped": self.flows.stopped()}

    def run_flow(self, payload: dict[str, Any]) -> dict[str, Any]:
        """执行一条串行链路（真实走宿主 /turn；runner=stub 只是离线演练，不花钱）。"""
        runner = str(payload.get("runner") or "host")
        if runner not in self.flows.adapters:
            return {"ok": False, "error": "未注册的智能体适配器"}
        try:
            record = self.flows.run(
                str(payload.get("start") or ""),
                max_hops=contract.clamp_int(payload.get("max_hops"), 1, 8, 8),
                confirm_cycle=bool(payload.get("confirm_cycle")),
                runner=runner,
            )
        except FlowRefused as error:
            return {"ok": False, "refused": True, "error": str(error), "stopped": self.flows.stopped()}
        except WorkbenchError as error:
            return {"ok": False, "error": str(error)}
        return {"ok": True, "run": record, "totals": self.flows.totals()}

    def stop_flow(self, payload: dict[str, Any]) -> dict[str, Any]:
        """全局急停/恢复（R2.4）。"""
        state = self.flows.set_stopped(bool(payload.get("stopped")), actor="user")
        return {"ok": True, "state": state}

    def list_flows(self, to: str = "", since: str = "") -> dict[str, Any]:
        """链路记录 + 累计成本 + 急停状态；带 to 时返回该笔记的下游跳（含 hops，P0-B）。"""
        if to:
            runs = self.flows.runs_for(to, since, limit=20)
            return {"ok": True, "runs": runs, "totals": self.flows.totals(), "state": self._state(),
                    "max_hops": contract.DEFAULT_MAX_HOPS, "filter": {"to": to, "since": since}}
        runs = []
        for run in self.flows.list_runs(20):
            trimmed = {key: value for key, value in run.items() if key != "hops"}
            trimmed["hop_count"] = len(run.get("hops") or [])
            runs.append(trimmed)
        return {"ok": True, "runs": runs, "totals": self.flows.totals(), "state": self._state(), "max_hops": contract.DEFAULT_MAX_HOPS}

    # ---------- UI 状态（M13 阶段 1：连线一键隐藏） ----------
    def edge_visibility(self) -> dict[str, Any]:
        """读连线可见性（持久化在 .fusion-workbench/ui-state.json，默认 visible=true）。"""
        path = self.root / "ui-state.json"
        visible = True
        try:
            data = self.records.read(path)
            visible = bool(data.get("visible", True))
        except (OSError, ValueError):
            visible = True  # 坏文件按默认显示，不让连接线状态把界面卡死
        return {"ok": True, "visible": visible}

    def set_edge_visibility(self, payload: dict[str, Any]) -> dict[str, Any]:
        """写连线可见性（原子写；返回 {ok, visible} 供前端/控制器确认）。"""
        visible = bool(payload.get("visible", True))
        self.records.write(
            self.root / "ui-state.json",
            {"visible": visible, "updatedAt": contract.utc_now()},
        )
        return {"ok": True, "visible": visible}

    def _state(self) -> dict[str, Any]:
        """读急停状态（不写盘）。"""
        try:
            return self.records.read(self.flows.state_file)
        except FileNotFoundError:
            return {"stopped": False}
        except ValueError:
            return {"stopped": True, "corrupt": True}
