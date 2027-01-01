"""
工作台写操作门面（M8）：单笔记对话回合 + 文件夹工作区节点。

所属层：应用层（workbench.actions）。
上游调用者：WorkbenchService（api.py）继承本 mixin。
下游依赖：contract / FlowRefused / WorkbenchError；self.notes/edges/zones/flows。

为什么独立成文件：api.py 已接近 400 行（CODE-STANDARD R1），把"动作"拆出来。
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from vivian_agent.workbench.transactions import atomic_action
from vivian_agent.shared.errors import FlowRefused, WorkbenchError
from vivian_agent.workbench import contract, graph as graph_mod
from vivian_agent.workbench.models import label_of, provider_catalog, resolve_selection


class WorkbenchActionsMixin:
    """api.py 的写操作扩展：run_note / create_workspace_node。"""

    def run_note(self, note_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        """
        单笔记真实回合（A1/B2）：默认拒发；confirm=true 才调用宿主 /turn，并把对话写回 log.md。

        请求体：
            {prompt?, confirm?, runner:"host"|"stub"?, follow_auto?:bool}
        返回：
            {ok, needs_confirm?, turn:{text,usage,elapsed_ms}, run, auto?}
        """
        return self.flows.requests.run(payload.get("request_id"), note_id, payload,
                                       lambda: self._execute_note(note_id, payload))

    def _execute_note(self, note_id, payload):
        try:
            note = self.notes.read(note_id)
        except WorkbenchError as error:
            return {"ok": False, "error": str(error)}
        meta = note["meta"]
        runner = str(payload.get("runner") or "host")
        if runner not in self.flows.adapters:
            return {"ok": False, "error": "未注册的智能体适配器"}
        prompt = str(payload.get("prompt") or "")
        if payload.get("confirm") is not True:
            size = len(prompt) + len(note["tabs"].get("task") or "") + len(note["tabs"].get("context") or "")
            return {
                "ok": False,
                "needs_confirm": True,
                "preview": {
                    "provider": label_of(meta.get("provider"), meta.get("model")),
                    "chars": size,
                    "note": meta["id"],
                    "endpoint": "本机宿主 → provider",
                },
                "hint": "默认拒发：确认后才会把这段内容发给 provider（PROMPT-SPEC §3.7）",
            }
        flow_permission = self.zones.enforce(meta, "flow_turn")
        write_permission = self.zones.enforce(meta, "write_note")
        if not flow_permission["allowed"] or not write_permission["allowed"]:
            return {
                "ok": False,
                "denied": True,
                "error": flow_permission["reason"] or write_permission["reason"],
                "permission": flow_permission,
            }
        try:
            outcome = self.flows.run_note(note_id, prompt=prompt, runner=runner)
        except WorkbenchError as error:
            return {"ok": False, "error": str(error)}
        result: dict[str, Any] = {
            "ok": bool(outcome.get("ok")),
            "turn": {"text": outcome.get("text") or "", "usage": outcome.get("usage"),
                     "elapsed_ms": outcome.get("elapsed_ms"),
                     "tools": outcome["run"]["hops"][0].get("tools", [])},
            "run": outcome.get("run"),
            "simulated": outcome.get("simulated"),
            # 这一回合请求的模型（空=宿主默认）：前端聊天记录据此显示"这条是谁答的"。
            "model": outcome.get("model") or "",
            "provider": outcome.get("provider") or "",
            "note": self.notes.read(note_id),
        }
        if not result["ok"]:
            result["error"] = outcome.get("error") or "回合失败"
            return result
        if payload.get("follow_auto"):
            result["auto"] = self._follow_auto(note_id, meta, str(outcome.get("text") or ""), runner)
        return result

    def _follow_auto(self, note_id: str, meta: dict[str, Any], text: str, runner: str) -> dict[str, Any]:
        """
        对话完成后的自动流转：成功/失败都必须有可读原因（不静默，PROMPT §3.3）。

        下游的 context.md 由 flows.run 的 input_origin 负责写入，这里只负责选目标与交代结果。
        """
        if self.flows.stopped():
            return {"ran": False, "reason": "stopped", "error": "全局急停已按下：自动流转未执行"}
        edges = [edge for edge in self.edges.list() if edge.get("from") == note_id]
        autos = [edge for edge in edges if edge.get("mode") == "auto"]
        upgraded = ""
        if len(autos) != 1 and not autos and len(edges) == 1:
            # P0-D：唯一出边是 manual + 用户勾了自动流转 = 明确意图 → 先升级成 auto（成环则不动）。
            candidate = {**edges[0], "mode": "auto"}
            trial = [item for item in self.edges.list() if item.get("id") != edges[0].get("id")] + [candidate]
            if graph_mod.auto_cycles(set(self.notes.ids()), trial):
                return {"ran": False, "reason": "cycle", "error": "把这条线改成 auto 会形成环，先手动调整"}
            try:
                self.edges.update(str(edges[0]["id"]), {"mode": "auto"})
                upgraded = str(edges[0]["id"])
            except WorkbenchError:
                upgraded = ""
            edges = [edge for edge in self.edges.list() if edge.get("from") == note_id]
            autos = [edge for edge in edges if edge.get("mode") == "auto"]
        if len(autos) != 1:
            reason, hint = self._auto_hint(edges, autos)
            return {"ran": False, "reason": reason, "error": hint}
        next_id = str(autos[0]["to"])
        try:
            continuation = self.flows.run(
                next_id,
                max_hops=max(1, contract.DEFAULT_MAX_HOPS - 1),
                runner=runner,
                input_override=text,
                input_origin=str(meta.get("title") or note_id),
                origin_id=note_id,
            )
        except (FlowRefused, WorkbenchError) as error:
            return {"ran": False, "refused": True, "reason": "refused", "error": str(error)}
        downstream = {"id": next_id, "title": str(self.notes.read(next_id)["meta"]["title"])}
        result: dict[str, Any] = {"ran": True, "downstream": downstream, "run": continuation}
        if upgraded:
            result["upgraded"] = upgraded
        return result

    def _auto_hint(self, edges: list[dict[str, Any]], autos: list[dict[str, Any]]) -> tuple[str, str]:
        """没有唯一 auto 下游时给出可执行的原因：分叉 / 只有 manual / 根本没有边。"""
        if len(autos) > 1:
            return "fork", f"有 {len(autos)} 条 auto 下游（只支持串行）：先删到只剩一条"
        if edges:
            return "manual-only", "这条箭头是手动（manual）——右键连接点选「连线（自动流转）」，或选中线右键「设为自动流转」"
        return "no-edge", "还没有下游箭头——右键连接点 →「连线（自动流转：上游输出进下游）」"

    @atomic_action
    def set_note_model(self, note_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        """
        每笔记切模型（M9 阶段 3）：校验选择 → 写 meta.json → 追加一行 log.md。

        请求体：
            {provider?, model?}：两个都空 = 跟随全局默认；否则必须成对且在模型目录里。
        返回：
            {ok, note, selection} 或 {ok:false, error} / {ok:false, denied:true}。

        为什么先校验再落盘：切换失败必须是"什么都没变"，不能让 meta 里出现半套配置。
        为什么写 log.md：每笔记的模型是用户对这个笔记做的决定，笔记自己的历史里应当看得见。
        """
        try:
            note = self.notes.read(note_id)
        except WorkbenchError as error:
            return {"ok": False, "error": str(error)}
        meta = note["meta"]
        catalog = provider_catalog(self.workspace)
        selection = resolve_selection(catalog, payload.get("provider"), payload.get("model"))
        if not selection["ok"]:
            return {"ok": False, "error": selection["error"], "catalog": self._catalog_summary(catalog)}
        permission = self.zones.enforce(meta, "write_note")
        if not permission["allowed"]:
            return {"ok": False, "denied": True, "error": permission["reason"], "permission": permission}
        previous = label_of(meta.get("provider"), meta.get("model"))
        current = label_of(selection["provider"], selection["model"])
        try:
            self.notes.update_meta(note_id, {"provider": selection["provider"], "model": selection["model"]})
            self.notes.append_tab(
                note_id,
                "log",
                f"## [模型切换 {contract.utc_now()}]\n\n- {previous} → {current}（actor=user）\n",
            )
        except WorkbenchError as error:
            return {"ok": False, "error": str(error)}
        return {"ok": True, "note": self.notes.read(note_id), "selection": selection, "previous": previous}

    def _catalog_summary(self, catalog: dict[str, Any]) -> dict[str, Any]:
        """给失败响应附上"可选哪些模型"（只含 slug/model，不含任何凭据字段）。"""
        return {
            "providers": [
                {"slug": item["slug"], "models": item["models"], "has_credential": item["has_credential"]}
                for item in catalog.get("providers") or []
            ],
            "default": catalog.get("default") or {},
        }

    @atomic_action
    def create_workspace_node(self, zone_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        """
        M8 D3：为方框指定一个文件夹作为工作区节点：
          - 该节点出现在这堆笔记最下端；
          - 与组内所有笔记连边（双向、manual，避免自动烧钱）；
          - 方框的 paths 收窄为该文件夹（D2 的服务端权限范围）。

        请求体：{folder, name?}
        """
        zone = self.zones.get(zone_id)
        if zone is None:
            return {"ok": False, "error": f"方框不存在: {zone_id}"}
        folder_raw = str(payload.get("folder") or "").strip()
        if not folder_raw:
            return {"ok": False, "error": "folder 不能为空（指定一个工作区文件夹）"}
        target = (self.workspace / folder_raw).resolve() if not Path(folder_raw).is_absolute() else Path(folder_raw).resolve()
        try:
            target.relative_to(self.workspace)
        except ValueError:
            return {"ok": False, "error": f"工作区文件夹必须在工作区内: {target}"}
        target.mkdir(parents=True, exist_ok=True)
        relative = target.relative_to(self.workspace).as_posix() or "."
        members = []
        for note_id in zone["members"]:
            try:
                members.append(self.notes.read(note_id)["meta"])
            except WorkbenchError:
                continue
        max_bottom = 120
        min_left = 60
        max_z = 1
        for meta in members:
            layout = meta["layout"]
            max_bottom = max(max_bottom, layout["y"] + layout["h"])
            min_left = min(min_left, layout["x"])
            max_z = max(max_z, layout["z"])
        try:
            workspace_note = self.notes.create(
                title=str(payload.get("name") or f"工作区 · {target.name}"),
                layout={"x": min_left, "y": max_bottom + 40, "w": 400, "h": 220, "z": max_z + 1},
                zone_id=zone_id,
                kind="workspace",
                folder=relative,
            )["meta"]
            self.zones.assign(workspace_note["id"], zone_id, actor="user", reason="workspace-node")
            self.zones.update(zone_id, {"paths": [relative]}, actor="user")
            note_ids = set(self.notes.ids())
            created_edges = []
            for meta in members:
                if meta["id"] == workspace_note["id"]:
                    continue
                pair = {meta["id"], workspace_note["id"]}
                if any({edge.get("from"), edge.get("to")} == pair for edge in self.edges.list()):
                    continue
                edge = self.edges.add({"from": meta["id"], "to": workspace_note["id"], "mode": "manual", "direction": "both"}, note_ids)
                created_edges.append(edge)
        except WorkbenchError as error:
            return {"ok": False, "error": str(error)}
        return {"ok": True, "note": self.notes.read(workspace_note["id"]), "edges": created_edges, "zone": self.zones.get(zone_id)}
