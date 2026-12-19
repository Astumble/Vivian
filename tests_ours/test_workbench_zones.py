"""
方框权限测试：服务端 zone->capability 校验、台账、拖动不改权限。

所属层：测试（tests_ours）。
"""

from __future__ import annotations

import json
from pathlib import Path

from vivian_agent.workbench.api import WorkbenchService


def _service(tmp_path: Path) -> WorkbenchService:
    """隔离工作区 + 门面。"""
    workspace = tmp_path / "ws"
    workspace.mkdir()
    return WorkbenchService(workspace, host_url="http://127.0.0.1:9")


def test_default_zone_is_workspace_and_membership_exclusive(tmp_path: Path) -> None:
    """默认方框是 workspace；把笔记挂到自定义方框后默认方框不再包含它。"""
    service = _service(tmp_path)
    note_id = service.create_note({"title": "A"})["note"]["meta"]["id"]
    zones = {zone["id"]: zone for zone in service.list_zones()["zones"]}
    assert zones["zone-default"]["capability"] == "workspace"
    assert note_id in zones["zone-default"]["members"]
    zone = service.create_zone({"name": "只读区", "capability": "readonly", "members": [note_id]})["zone"]
    zones = {item["id"]: item for item in service.list_zones()["zones"]}
    assert note_id in zones[zone["id"]]["members"]
    assert note_id not in zones["zone-default"]["members"]


def test_readonly_zone_denies_content_write(tmp_path: Path) -> None:
    """越权写 md 被服务端拒绝（不是前端拦的）。"""
    service = _service(tmp_path)
    note_id = service.create_note({"title": "C"})["note"]["meta"]["id"]
    service.create_zone({"name": "只读资料", "capability": "readonly", "members": [note_id]})
    result = service.patch_note(note_id, {"task": "越权写入"})
    assert result["ok"] is False and result["denied"] is True
    assert "readonly" in result["error"]
    assert service.read_note(note_id)["note"]["tabs"]["task"].startswith("# C")


def test_drag_layout_does_not_change_permission(tmp_path: Path) -> None:
    """R1.2：拖动只改 layout，zone_id 不变；随后内容写仍然被拒。"""
    service = _service(tmp_path)
    note_id = service.create_note({"title": "D"})["note"]["meta"]["id"]
    service.create_zone({"name": "只读区", "capability": "readonly", "members": [note_id]})
    before = service.read_note(note_id)["note"]["meta"]
    moved = service.patch_note(note_id, {"layout": {"x": 500, "y": 320, "w": 360, "h": 260, "z": 9}})
    after = moved["note"]["meta"]
    assert moved["ok"] is True
    assert after["layout"]["x"] == 500
    assert after["zone_id"] == before["zone_id"]
    denied = service.patch_note(note_id, {"task": "还是越权"})
    assert denied["ok"] is False


def test_unknown_zone_is_readonly_fail_closed(tmp_path: Path) -> None:
    """meta.zone_id 指向不存在的方框 => 只读（不变式 1）。"""
    service = _service(tmp_path)
    note_id = service.create_note({"title": "E"})["note"]["meta"]["id"]
    meta_file = tmp_path / "ws" / ".fusion-workbench" / "nodes" / note_id / "meta.json"
    meta = json.loads(meta_file.read_text(encoding="utf-8"))
    meta["zone_id"] = "z-20261017-ghost00"
    meta_file.write_text(json.dumps(meta), encoding="utf-8")
    permission = service.check_capability({"note_id": note_id, "action": "write_note"})["permission"]
    assert permission["allowed"] is False
    assert permission["capability"] == "readonly"


def test_workspace_path_whitelist_and_machine_override(tmp_path: Path) -> None:
    """workspace 只能写白名单前缀；machine 可以越出白名单。"""
    workspace = tmp_path / "ws"
    workspace.mkdir()
    (workspace / "docs").mkdir()
    service = WorkbenchService(workspace, host_url="http://127.0.0.1:9")
    note_id = service.create_note({"title": "F"})["note"]["meta"]["id"]
    zone = service.create_zone({"name": "文档区", "capability": "workspace", "paths": ["docs"], "members": [note_id]})["zone"]
    allowed = service.check_capability({"note_id": note_id, "action": "write_path", "path": "docs/a.md"})["permission"]
    denied = service.check_capability({"note_id": note_id, "action": "write_path", "path": "outside.md"})["permission"]
    assert allowed["allowed"] is True
    assert denied["allowed"] is False
    service.update_zone(zone["id"], {"capability": "machine"})
    upgraded = service.check_capability({"note_id": note_id, "action": "write_path", "path": "outside.md"})["permission"]
    assert upgraded["allowed"] is True


def test_danger_exec_requires_server_side_approval(tmp_path: Path) -> None:
    """R1.5：exec 需要服务端写下的审批记录；UI 传 approve 不算数。"""
    service = _service(tmp_path)
    note_id = service.create_note({"title": "G"})["note"]["meta"]["id"]
    zone = service.create_zone({"name": "危险区", "capability": "danger", "members": [note_id]})["zone"]
    denied = service.check_capability({"note_id": note_id, "action": "exec"})["permission"]
    assert denied["allowed"] is False and denied.get("needs_approval") is True
    service.approve({"zone_id": zone["id"], "action": "exec", "path": "echo hi"})
    allowed = service.check_capability({"note_id": note_id, "action": "exec"})["permission"]
    assert allowed["allowed"] is True


def test_membership_change_is_ledgered(tmp_path: Path) -> None:
    """改成员/改档位都写台账（R1.6）。"""
    service = _service(tmp_path)
    note_id = service.create_note({"title": "H"})["note"]["meta"]["id"]
    zone = service.create_zone({"name": "记录区", "capability": "readonly", "members": [note_id]})["zone"]
    service.update_zone(zone["id"], {"capability": "workspace"})
    ledger = service.list_zones()["ledger"]
    actions = [row["action"] for row in ledger]
    assert "zone-created" in actions
    assert "members-set" in actions
    assert "zone-updated" in actions
