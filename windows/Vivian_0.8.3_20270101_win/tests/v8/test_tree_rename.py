"""Real, fresh workspaces. Never open a user project or an external window."""
from pathlib import Path
import json
import os
import pytest
from native_app.studio import Studio
from vivian_agent.ui.route_dispatch import post_resource
from vivian_agent.workbench.api import WorkbenchService


def rename(wb, kind, path, name, **more):
    return post_resource(wb, "/api/files/rename", dict(kind=kind, path=path, name=name, **more))


@pytest.mark.parametrize("kind", ["note","chat","script"])
def test_rename_and_move_tree_with_contents(tmp_path: Path, kind):
    root = tmp_path / "work"
    wb = WorkbenchService(root)
    (root/"资料/旧").mkdir(parents=True)
    file = root/"资料/旧/项目.md"
    file.write_bytes(b"abc")
    item = wb.create_note(dict(kind=kind,folder="资料/旧",title="简报"))["note"]["meta"]["id"]
    assert wb.patch_note(item,dict(title="  新计划  ",task="合成草稿"))["ok"]
    other = wb.create_note(dict(title="独立项"))["note"]["meta"]["id"]
    result = rename(wb,"file","资料/旧/项目.md","图表.md")
    assert result["ok"] and result["path"]=="资料/旧/图表.md"
    result = rename(wb,"dir","资料","新资料")
    assert result["ok"] and result["path"]=="新资料"
    assert (root/"新资料/旧/图表.md").read_bytes()==b"abc"
    wb = WorkbenchService(root)
    saved=wb.read_note(item)["note"]
    assert saved["meta"]["folder"]=="新资料/旧" and saved["meta"]["title"]=="新计划"
    assert saved["tabs"]["task"]=="合成草稿"
    assert wb.read_note(other)["note"]["meta"]["folder"]==""
    assert not (root/"资料").exists()


def test_project_display_name_keeps_path_and_custom_fields(tmp_path):
    root=tmp_path/"work"
    wb=WorkbenchService(root)
    assert rename(wb,"project","","工作区改名")["ok"]
    studio=Studio(wb)
    assert studio.request(dict(action="list"))["title"]=="工作区改名"
    assert studio.request(dict(action="create-in-folder",title="甲",parent=""))["ok"]
    flow=root/"甲"
    m=flow/"Vivian.flow.json"
    m.write_text(json.dumps(dict(json.loads(m.read_text("utf8")),extra=7)),"utf8")
    child=WorkbenchService(flow)
    assert child.create_note(dict(title="合成节点"))["ok"]
    assert rename(wb,"project","甲","乙")["ok"]
    assert json.loads(m.read_text("utf8"))["extra"]==7
    assert Studio(child).request(dict(action="list"))["title"]=="乙"
    listing=wb.list_files({"path":""})["entries"]
    assert any(e["type"]=="project" and e["name"]=="乙" and e["path"]=="甲" for e in listing)
    assert len(WorkbenchService(flow).notes.ids())==1
    assert not rename(wb,"dir","甲","丙")["ok"]
    assert not rename(wb,"file","甲/Vivian.flow.json","危险.json")["ok"]
    assert not rename(wb,"project",str(flow),"越界")["ok"]
    assert not rename(wb,"project","甲","重"*81)["ok"]


def test_guarded_names_collisions_and_links(tmp_path):
    root=tmp_path/"work"
    wb=WorkbenchService(root)
    (root/"目录").mkdir()
    src=root/"a.txt"
    src.write_bytes(b"a")
    (root/"b.txt").write_bytes(b"b")
    (tmp_path/"z.txt").write_bytes(b"z")
    for kind,path,new in [
        ("dir","","invalid"),("dir","目录",".."),("dir","目录","a.txt"),
        ("dir",".fusion-workbench","目录2"),("file","../z.txt","e.txt"),
        ("file","a.txt","b.txt"),("file","a.txt","../b.txt"),("file","a.txt","new.exe"),
        ("file","a.txt","Vivian.flow.json"),("file","a.txt","COM1.txt"),
        ("file","a.txt","  "),("file","a.txt","a.txt:meta"),("file","a.txt",".foo"),
        ("project","目录","hey"),("dir","a.txt","x"),("file","目录","x.txt"),
        ("script","a.txt","b.txt"),("file",None,"b.txt"),("file","a.txt",[])]:
        result=rename(wb,kind,path,new)
        assert not result.get("ok") and result.get("error"),(kind,path,new)
    os.link(src,root/"hard.txt")
    assert not rename(wb,"file","hard.txt","changed.txt")["ok"]
    assert (tmp_path/"z.txt").read_bytes()==b"z"
    assert src.read_bytes()==b"a" and (root/"b.txt").read_bytes()==b"b"
    assert (root/"目录").is_dir()


def test_folder_error_restores_original_mapping(tmp_path,monkeypatch):
    root=tmp_path/"work"
    wb=WorkbenchService(root)
    (root/"组").mkdir()
    ids=[wb.create_note(dict(folder="组",title=str(i)))["note"]["meta"]["id"] for i in range(2)]
    write=wb.notes.update_meta
    def fail_second(item,patch):
        if item==ids[1] and patch.get("folder")=="新组":
            raise OSError("simulated interruption")
        return write(item,patch)
    monkeypatch.setattr(wb.notes,"update_meta",fail_second)
    assert not rename(wb,"dir","组","新组")["ok"]
    assert (root/"组").is_dir() and not (root/"新组").exists()
    assert [WorkbenchService(root).notes.read_meta(it)["folder"] for it in ids]==["组","组"]
