"""Only temporary workspace items. No desktop, private library or trash service."""
from pathlib import Path
import pytest
from native_app.studio import Studio
from vivian_agent.workbench.api import WorkbenchService


def trash(studio, kind, path, confirm=True):
    return studio.request(dict(action="trash", kind=kind, path=path, confirm=confirm))


def test_restore_folder_and_diagrams_without_swallowing_other_notes(tmp_path):
    root = tmp_path / "workspace"
    wb = WorkbenchService(root)
    studio = Studio(wb)
    (root/"A/子").mkdir(parents=True)
    (root/"B").mkdir()
    node = wb.create_note(dict(title="会话",kind="chat",folder="A/子"))["note"]["meta"]["id"]
    for parent in ("A", "B"):
        assert studio.request(dict(action="create-in-folder",parent=parent,title="图"))["ok"]
    original = root/"A/图/Vivian.flow.json"
    content = original.read_bytes()
    assert not trash(studio,"dir","A",False)["ok"]
    assert original.exists()
    result = trash(studio,"dir","A")
    assert result["ok"] and not (root/"A").exists()
    assert (root/"B/图/Vivian.flow.json").read_bytes()==content
    assert wb.read_note(node)["note"]["meta"]["folder"] == ""
    studio = Studio(wb)
    entries = studio.request(dict(action="trash-list"))["items"]
    assert entries[0]["path"]=="A"
    (root/"A").mkdir()
    undo = dict(action="restore",ticket=result["ticket"])
    assert not studio.request(undo)["ok"]
    (root/"A").rename(root/"other")
    assert studio.request(undo)["ok"]
    assert original.read_bytes()==content and wb.read_note(node)["note"]["meta"]["folder"]=="A/子"
    assert not studio.request(undo)["ok"]
    assert not studio.request(dict(action="trash-list"))["items"]


@pytest.mark.parametrize("kind,path", [("dir",""),("dir",".."),("dir","A/.."),("dir",".fusion-workbench"),
    ("dir","Scripts"),("file","../outside.md"),("file","A/f.bin"),("file","A/图/Vivian.flow.json"),
    ("dir","A/图"),("project","A"),("file","A/f.md:stream"),("file","A//f.md")])
def test_protected_paths(tmp_path,kind,path):
    root = tmp_path/"workspace"
    studio = Studio(WorkbenchService(root))
    (root/"A").mkdir()
    (root/"Scripts").mkdir(exist_ok=True)
    assert studio.request(dict(action="create-in-folder",parent="A",title="图"))["ok"]
    for p in (root/"A/f.md",root/"A/f.bin",tmp_path/"outside.md"):
        p.write_bytes(b"preserve")
    assert not trash(studio,kind,path)["ok"]
    assert not studio.request(dict(action="restore",ticket="../outside.md"))["ok"]
    assert (root/"A/图/Vivian.flow.json").is_file()
    assert (tmp_path/"outside.md").read_bytes()==b"preserve"


def test_file_project_and_root_link(tmp_path):
    root = tmp_path/"workspace"
    studio = Studio(WorkbenchService(root))
    (root/"a.md").write_bytes(b"text")
    assert studio.request(dict(action="create-in-folder",parent="",title="图"))["ok"]
    for kind, path in [("file","a.md"), ("project","图"), ("project","")]:
        result = trash(studio,kind,path)
        assert result["ok"] and result["ticket"]
        if path:
            assert not (root/path).exists()
        else:
            assert studio.request(dict(action="list"))["rootHidden"]
            assert (root/"a.md").is_file() and (root/"图/Vivian.flow.json").is_file()
        assert studio.request(dict(action="restore",ticket=result["ticket"]))["ok"]
        assert (root/path).exists()
    assert (root/"a.md").read_bytes()==b"text"
