"""Desktop actions, exercised in a temporary workspace without real model requests."""
from types import SimpleNamespace
from hashlib import sha256
from pathlib import Path
import struct

import pytest
from jsonschema import Draft202012Validator

from vivian_agent.hive.desktop import desktop
from vivian_agent.hive.service import Hive
from vivian_agent.presentation.v1 import SPEC
from vivian_agent.workbench.api import WorkbenchService
from native_app.studio import Studio, project_path
from vivian_agent.ui.routes import static_asset


def test_hive_only_offers_real_rooms(tmp_path):
    wb = SimpleNamespace(root=tmp_path, flows=SimpleNamespace(stopped=lambda: False))
    old = Hive(tmp_path).create("old", goal="旧演练", members=[dict(name="模拟", profile="test")], demo=True)
    real = desktop(wb, dict(action="create", request="new", members=["校对"], goal="工作"))["room"]
    assert desktop(wb, dict(action="list")) == dict(rooms=[dict(id=real["id"], goal="工作")])
    assert desktop(wb, dict(action="open", room=real["id"]))["room"]["goal"] == "工作"
    with pytest.raises(ValueError):
        desktop(wb, dict(action="open", room=old["id"]))
    schema = Draft202012Validator(SPEC["components"]["schemas"]["HiveCommand"])
    for op in ("demo", "next"):
        cmd = dict(action=op, request="test", room=old["id"], goal="旧演练")
        assert not schema.is_valid(cmd)
        with pytest.raises(ValueError):
            desktop(wb, cmd)
    assert Hive(tmp_path).inspect_room(old["id"])["goal"] == "旧演练"


def test_current_project_file_reopens_same_graph_without_overwriting(tmp_path):
    root = tmp_path / "手稿"
    studio = Studio(WorkbenchService(root))
    marker = root / "Vivian.flow.json"
    assert not marker.exists()
    result = studio.request({"action": "project-file"})
    assert result == {"ok": True, "path": str(marker)}
    assert project_path(result["path"]) == root
    assert studio.request(dict(action="open", path=str(marker))) == dict(ok=True, path=str(root), current=True)
    original = '{"format":"Vivian.flow/1","title":"其他名称","custom":true}'
    marker.write_text(original, encoding="utf8")
    assert studio.request({"action": "project-file"}) == result
    assert marker.read_text("utf8") == original
    marker.write_text("invalid", encoding="utf8")
    assert not studio.request({"action": "project-file"})["ok"]
    assert marker.read_text("utf8") == "invalid"


@pytest.mark.parametrize("kind", ["chat", "note", "script"])
def test_move_file_preserves_node_identity_and_validates_folder(tmp_path, kind):
    wb = WorkbenchService(tmp_path / "project")
    (wb.workspace / "资料").mkdir()
    node = wb.create_note(dict(kind=kind, title="文件"))["note"]["meta"]["id"]
    result = wb.patch_note(node, dict(folder="资料"))
    assert result["ok"] and result["note"]["meta"]["folder"] == "资料"
    assert not wb.patch_note(node, dict(folder=".."))["ok"]
    assert wb.read_note(node)["note"]["meta"]["id"] == node
    assert wb.patch_note(node, dict(folder=""))["ok"]


def test_desktop_and_launcher_share_the_original_art():
    root = Path(__file__).resolve().parents[2]
    ui = root / "app/src/vivian_agent/ui"
    assert static_asset("/vivian.png") == ("vivian.png", "image/png")
    assert static_asset("/favicon.ico") == ("vivian-agent.ico", "image/x-icon")
    assert sha256((ui / "vivian.png").read_bytes()).hexdigest() == (
        "84de1af570d0b16a5378605fbafd136b76ef5436eb6580b511be88c7d6ac5503"
    )
    ico = (ui / "vivian-agent.ico").read_bytes()
    exe = (root / "Vivian.exe").read_bytes()
    count = struct.unpack_from("<H", ico, 4)[0]
    sizes = set()
    for index in range(count):
        width, height, length, start = struct.unpack_from("<BB6xII", ico, 6 + index * 16)
        assert width == height and length > 0
        assert ico[start:start + length] in exe
        sizes.add(width or 256)
    assert {16, 24, 32, 48, 64, 128, 256} <= sizes
