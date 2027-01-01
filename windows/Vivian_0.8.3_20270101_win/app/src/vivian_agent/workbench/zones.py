"""
方框存储 + 能力策略：zones/<id>.json、成员变更台账、服务端 zone_id -> capability 校验。

所属层：领域层（workbench）。
上游调用者：workbench/api.py、flows.py。
下游依赖：notes.py（成员变更要写回 meta.zone_id）、contract.py、shared.atomic_io。

R1 条款落点：
  R1.1 方框只是意图可视化，真实权限由 zone_id 决定 -> resolve() 只看 meta.zone_id；
  R1.2 zone_id 绑笔记 ID，不绑坐标 -> 拖动只改 layout，永远碰不到 zone_id；
  R1.3 zone -> capability 映射落盘为 JSON -> zones/<id>.json 的 capability 字段；
  R1.4 每次动作前服务端重新校验 -> enforce() 是唯一入口；
  R1.5 不接受 UI 说已批准 -> exec 需要服务端自己写的审批台账；
  R1.6 改成员 = 显式操作 + 记账 -> assign/set_members 都写 ledger.jsonl。
"""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

from vivian_agent.shared.atomic_io import write_text_atomic
from vivian_agent.shared.errors import WorkbenchError, ZoneNotFound
from vivian_agent.workbench import contract
from vivian_agent.workbench.notes import NoteStore
from vivian_agent.workbench.transactions import remember


class ZoneStore:
    """zones/ 目录与能力策略（服务端权限事实的唯一来源）。"""

    def __init__(self, root: Path, workspace: Path, notes: NoteStore) -> None:
        """
        参数：
            root: 工作台存储根。
            workspace: 工作区根（解析 zone.paths 的相对路径前缀）。
            notes: 笔记存储（成员变更时要回写 meta.zone_id）。
        """
        self.root = Path(root)
        self.workspace = Path(workspace).resolve()
        self.notes = notes
        self.records = notes.records
        self.zones_dir = self.root / "zones"
        self.ledger_file = self.zones_dir / "ledger.jsonl"

    # ---------- 初始化 ----------
    def ensure(self) -> None:
        """建 zones/ 与默认方框，并把"没有合法 zone 的笔记"收进默认方框（fail-closed 的正向初始化）。"""
        self.zones_dir.mkdir(parents=True, exist_ok=True)
        if not self.records.exists(self.zones_dir / f"{contract.DEFAULT_ZONE_ID}.json"):
            default = contract.normalize_zone(
                {"name": "默认工作区", "capability": "workspace", "paths": ["."], "color": contract.CAPABILITY_COLOR["workspace"]},
                contract.DEFAULT_ZONE_ID,
            )
            self.records.write(self.zones_dir / f"{contract.DEFAULT_ZONE_ID}.json", default)
            self._ledger({"action": "zone-created", "zone_id": contract.DEFAULT_ZONE_ID, "capability": "workspace", "actor": "system"})
        # 不做"猜测式修复"：只有 meta.zone_id 缺失/指向不存在方框时才落到默认方框，并记账。
        # Reconcile imported notes once per zone. Metadata is authoritative;
        # never grant membership from another zone's stale list.
        zones = {zone["id"]: zone for zone in self.list()}
        expected = {z: [] for z in zones}
        for note_id in self.notes.ids():
            zone_id = self.notes.read_meta(note_id)["zone_id"]
            if zone_id not in zones:
                self.assign(note_id, contract.DEFAULT_ZONE_ID, actor="system", reason="zone missing -> fail-closed to default")
                zone_id = contract.DEFAULT_ZONE_ID
            expected[zone_id].append(note_id)
        for zone_id, ids in expected.items():
            before = self.get(zone_id)["members"]
            wanted = set(ids)
            if set(before) != wanted:
                existing = set(before)
                ordered = [n for n in before if n in wanted] + [n for n in ids if n not in existing]
                self.set_members(zone_id, ordered, actor="system")

    def list(self) -> list[dict[str, Any]]:
        """读全部方框（按 id 排序，默认方框在最前）。"""
        rows: list[dict[str, Any]] = []
        for file in self.records.children(self.zones_dir):
            try:
                zone = contract.normalize_zone(self.records.read(file), file.stem)
            except (ValueError, OSError):
                continue
            rows.append(zone)
        rows.sort(key=lambda item: (item["id"] != contract.DEFAULT_ZONE_ID, item["id"]))
        return rows

    def get(self, zone_id: str) -> dict[str, Any] | None:
        """按 id 读一个方框；不存在返回 None（调用方必须 fail-closed）。"""
        if not contract.valid_zone_id(zone_id or ""):
            return None
        file = self.zones_dir / f"{zone_id}.json"
        try:
            return contract.normalize_zone(self.records.read(file), zone_id)
        except (ValueError, OSError):
            return None

    def resolve(self, meta: dict[str, Any]) -> dict[str, Any]:
        """笔记所属方框；找不到就返回一个只读的虚拟方框（不变式 1：未知 zone = readonly）。"""
        zone = self.get(str(meta.get("zone_id") or ""))
        if zone:
            return zone
        return {
            "id": str(meta.get("zone_id") or "(missing)"),
            "name": "缺失方框（fail-closed）",
            "capability": "readonly",
            "paths": [],
            "members": [],
            "color": contract.CAPABILITY_COLOR["readonly"],
            "missing": True,
        }

    # ---------- 写 ----------
    def create(self, payload: dict[str, Any], *, actor: str = "user") -> dict[str, Any]:
        """新建方框（capacity 默认 readonly；刚建的方框不含成员）。"""
        zone_id = contract.new_zone_id()
        zone = contract.normalize_zone(payload, zone_id)
        zone["members"] = []
        self.records.write(self.zones_dir / f"{zone_id}.json", zone)
        self._ledger({"action": "zone-created", "zone_id": zone_id, "capability": zone["capability"], "actor": actor})
        return zone

    def update(self, zone_id: str, patch: dict[str, Any], *, actor: str = "user") -> dict[str, Any]:
        """改方框的 name / capability / paths（显式操作 + 记账；改档位立即影响所有成员）。"""
        zone = self.get(zone_id)
        if zone is None:
            raise ZoneNotFound(f"方框不存在: {zone_id}")
        before = dict(zone)
        for key in ("name", "capability", "paths", "color"):
            if key in patch:
                zone[key] = patch[key]
        normalized = contract.normalize_zone({**zone, "createdAt": before.get("createdAt")}, zone_id)
        normalized["updatedAt"] = contract.utc_now()
        self.records.write(self.zones_dir / f"{zone_id}.json", normalized)
        self._ledger(
            {
                "action": "zone-updated",
                "zone_id": zone_id,
                "before": {k: before.get(k) for k in ("name", "capability", "paths")},
                "after": {k: normalized.get(k) for k in ("name", "capability", "paths")},
                "actor": actor,
            }
        )
        return normalized

    def assign(self, note_id: str, zone_id: str, *, actor: str = "user", reason: str = "") -> dict[str, Any]:
        """把单个笔记改挂到另一个方框（显式操作 + 记账；不因拖动而触发）。"""
        zone = self.get(zone_id)
        if zone is None:
            raise ZoneNotFound(f"方框不存在: {zone_id}")
        meta = self.notes.read(note_id)["meta"]
        source_zone = self.get(meta["zone_id"])
        if source_zone and source_zone["id"] != zone["id"]:
            source_zone["members"] = [item for item in source_zone["members"] if item != note_id]
            self.records.write(self.zones_dir / f"{source_zone['id']}.json", source_zone)
        if note_id not in zone["members"]:
            zone["members"] = list(zone["members"]) + [note_id]
            self.records.write(self.zones_dir / f"{zone['id']}.json", zone)
        self.notes.update_meta(note_id, {"zone_id": zone["id"]})
        self._ledger({"action": "note-assigned", "note_id": note_id, "from": meta["zone_id"], "to": zone["id"], "actor": actor, "reason": reason})
        return self.notes.read(note_id)["meta"]

    def set_members(self, zone_id: str, members: list[str], *, actor: str = "user") -> dict[str, Any]:
        """显式设置方框成员（成员变更的另一个入口；同样记账）。"""
        zone = self.get(zone_id)
        if zone is None:
            raise ZoneNotFound(f"方框不存在: {zone_id}")
        known = set(self.notes.ids())
        cleaned = [item for item in dict.fromkeys(members) if item in known]
        before = list(zone["members"])
        zone["members"] = cleaned
        zone["updatedAt"] = contract.utc_now()
        self.records.write(self.zones_dir / f"{zone_id}.json", zone)
        # 一个笔记只能属于一个方框：从其它方框的成员表里摘掉它，避免"同一 id 挂两处"。
        for other in self.list():
            if other["id"] == zone_id:
                continue
            lost = [item for item in other["members"] if item in cleaned]
            kept = [item for item in other["members"] if item not in cleaned]
            if kept != other["members"]:
                other["members"] = kept
                other["updatedAt"] = contract.utc_now()
                self.records.write(self.zones_dir / f"{other['id']}.json", other)
                self._ledger({"action": "members-steal", "zone_id": other["id"], "lost": lost, "to": zone_id, "actor": actor})
        for note_id in cleaned:
            if self.notes.read_meta(note_id)["zone_id"] != zone_id:
                self.notes.update_meta(note_id, {"zone_id": zone_id})
        # 被移出本方框、但 meta 仍指向本方框的笔记：落回默认方框（fail-closed 的正向修复）。
        default = self.get(contract.DEFAULT_ZONE_ID)
        for note_id in before:
            if note_id not in known or note_id in cleaned or default is None:
                continue
            meta = self.notes.read(note_id)["meta"]
            if meta["zone_id"] == zone_id:
                self.notes.update_meta(note_id, {"zone_id": contract.DEFAULT_ZONE_ID})
                if note_id not in default["members"]:
                    default["members"] = list(default["members"]) + [note_id]
                    self.records.write(self.zones_dir / f"{contract.DEFAULT_ZONE_ID}.json", default)
        self._ledger({"action": "members-set", "zone_id": zone_id, "before": before, "after": cleaned, "actor": actor})
        return zone

    def detach_note(self, note_id: str) -> None:
        """删除笔记时把它从所有方框成员里摘掉（不让成员列表留悬空 id）。"""
        for zone in self.list():
            if note_id in zone["members"]:
                zone["members"] = [item for item in zone["members"] if item != note_id]
                zone["updatedAt"] = contract.utc_now()
                self.records.write(self.zones_dir / f"{zone['id']}.json", zone)
                self._ledger({"action": "members-detach", "zone_id": zone["id"], "note_id": note_id, "actor": "system"})

    # ---------- 权限（R1.4） ----------
    def enforce(self, meta: dict[str, Any], action: str, *, path: str | None = None) -> dict[str, Any]:
        """
        服务端权限校验：每次工具/写操作前调用，返回结构化结果。

        参数：
            meta: 目标笔记的 meta（zone_id 是唯一依据，屏幕坐标完全不参与）。
            action: read / write_note / flow_turn / write_path / exec。
            path: action=write_path 时的目标路径（相对工作区或绝对路径）。

        返回：
            {allowed, capability, required, reason, needs_approval?}
        """
        if action not in contract.ACTION_RANK:
            raise WorkbenchError(f"未知动作: {action}")
        zone = self.resolve(meta)
        capability = str(zone.get("capability") or "readonly")
        have = contract.CAPABILITY_RANK.get(capability, 0)
        required = contract.ACTION_RANK[action]
        result: dict[str, Any] = {
            "allowed": False,
            "zone_id": zone.get("id"),
            "capability": capability,
            "required": action,
            "reason": "",
        }
        if action == "exec":
            if capability != "danger":
                result["reason"] = f"能力档位 {capability} 不能执行命令（需要 danger）"
                return result
            approval = self.latest_approval(zone["id"], "exec")
            if approval is None:
                result["needs_approval"] = True
                result["reason"] = "danger 档位逐次审批：服务端没有 60s 内的审批记录（fail-closed）"
                return result
        if have < required:
            result["reason"] = f"能力档位 {capability} 不足以执行 {action}（需要 {required}）"
            return result
        if action == "write_path":
            allowed, reason = self._path_allowed(zone, path)
            if not allowed:
                result["reason"] = reason
                return result
        result["allowed"] = True
        result["reason"] = "ok"
        return result

    def _path_allowed(self, zone: dict[str, Any], path: str | None) -> tuple[bool, str]:
        """写路径白名单：workspace 只许 zone.paths 前缀内；machine/danger 不限。"""
        if contract.CAPABILITY_RANK.get(zone.get("capability") or "readonly", 0) >= contract.CAPABILITY_RANK["machine"]:
            return True, "ok"
        if not path:
            return False, "write_path 缺少 path"
        candidate = Path(path)
        target = (candidate if candidate.is_absolute() else (self.workspace / candidate)).resolve()
        try:
            target.relative_to(self.workspace)
        except ValueError:
            return False, f"路径在工作区外: {target}"
        for prefix in zone.get("paths") or ["."]:
            base = (self.workspace / prefix).resolve()
            try:
                target.relative_to(base)
                return True, "ok"
            except ValueError:
                continue
        return False, f"路径不在本方框白名单 {zone.get('paths')} 内: {path}"

    def approve(self, zone_id: str, action: str, *, path: str = "", actor: str = "user") -> dict[str, Any]:
        """服务端产生一条审批记录（R1.5：审批事实只能由服务端写，UI 传的 approve 不算数）。"""
        if self.get(zone_id) is None:
            raise ZoneNotFound(f"方框不存在: {zone_id}")
        record = {"action": "approval", "zone_id": zone_id, "target_action": action, "path": path, "actor": actor, "at": time.time()}
        self._ledger(record)
        return {"zone_id": zone_id, "action": action, "at": record["at"]}

    def latest_approval(self, zone_id: str, action: str, *, within_s: float = 60.0) -> dict[str, Any] | None:
        """最近 60 秒内该方框对某动作的审批记录（没有就 None）。"""
        now = time.time()
        for row in reversed(self._read_ledger()):
            if row.get("action") != "approval" or row.get("zone_id") != zone_id:
                continue
            if row.get("target_action") != action:
                continue
            if now - float(row.get("at") or 0) <= within_s:
                return row
        return None

    # ---------- 台账 ----------
    def _ledger(self, record: dict[str, Any]) -> None:
        """向 ledger.jsonl 追加一条记录（权限/成员变更必须留痕，R1.6）。"""
        row = {**record, "ts": contract.utc_now()}
        self.ledger_file.parent.mkdir(parents=True, exist_ok=True)
        existing = self.ledger_file.read_text(encoding="utf-8") if self.ledger_file.is_file() else ""
        remember(self.ledger_file)
        write_text_atomic(self.ledger_file, existing + json.dumps(row, ensure_ascii=False) + "\n")

    def _read_ledger(self) -> list[dict[str, Any]]:
        """读台账（坏行跳过：写一半的行不该让权限判断崩掉）。"""
        if not self.ledger_file.is_file():
            return []
        rows: list[dict[str, Any]] = []
        for line in self.ledger_file.read_text(encoding="utf-8").splitlines():
            try:
                item = json.loads(line)
            except ValueError:
                continue
            if isinstance(item, dict):
                rows.append(item)
        return rows

    def ledger(self, limit: int = 100) -> list[dict[str, Any]]:
        """最近 N 条台账（UI 的权限面板/验证报告要能看见"谁改了什么"）。"""
        return self._read_ledger()[-limit:]

