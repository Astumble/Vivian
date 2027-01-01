"""Exercise the same local diagram router as Qt, with temporary independent stores."""
from pathlib import Path
from native_app.studio import Studio
from vivian_agent.service import LocalService
from vivian_agent.bootstrap.workspace import close_workbench


def test_scoped_tabs_reopen_and_close(tmp_path):
    from native_app.diagram_tabs import DiagramTabs
    host = LocalService(tmp_path/"workspace", note_limit=500)
    studio = Studio(host.workbench)
    tabs = DiagramTabs(studio, lambda path: (LocalService(path), {}))
    try:
        docs = [tabs.request(dict(action="create-in-folder",parent="",title=name)) for name in ("甲","乙")]
        a,b = docs
        assert a["ok"] and b["ok"] and a["tab"]!=b["tab"]
        assert tabs.request(dict(action="open",path=a["path"]))["tab"]==a["tab"]
        assert tabs.acquire("missing") is None
        first = tabs.acquire(a["tab"])
        second = tabs.acquire(b["tab"])
        assert not tabs.request(dict(action="close-tab",tab=a["tab"]))["ok"]
        meta=first.service.workbench.create_note(dict(title="独有节点"))["note"]["meta"]
        assert not second.service.workbench.notes.ids() and not host.workbench.notes.ids()
        assert not tabs.request(dict(action="trash",kind="project",path="甲",confirm=True))["ok"]
        tabs.release(first)
        tabs.release(second)
        assert tabs.request(dict(action="close-tab",tab=a["tab"]))["ok"]
        assert tabs.acquire(a["tab"]) is None
        restored=tabs.request(dict(action="open",path=str(Path(a["path"])/"Vivian.flow.json")))
        tab=tabs.acquire(restored["tab"])
        assert meta["id"] in tab.service.workbench.notes.ids()
        tabs.release(tab)
    finally:
        tabs.shutdown()
        close_workbench(host.workbench)
    assert not list((tmp_path/"workspace").rglob(".desktop.lock"))

def test_toolbar_uses_selected_folder_and_template(tmp_path):
    host = LocalService(tmp_path/"workspace", note_limit=500)
    try:
        (host.workspace/"资料").mkdir()
        studio=Studio(host.workbench)
        request=dict(action="create",parent="资料",title="分析",template="wiki")
        result=studio.request(request)
        assert result["ok"] and Path(result["path"]).parent==host.workspace/"资料"
        assert not studio.request(request)["ok"]
        assert not studio.request(dict(request,parent=".."))["ok"]
        assert not studio.request(dict(request,parent="资料/分析"))["ok"]
        assert not studio.request(dict(request,parent=".fusion-workbench"))["ok"]
        child=LocalService(Path(result["path"]))
        try:
            assert len(child.workbench.notes.ids())==4
        finally:
            close_workbench(child.workbench)
    finally:
        close_workbench(host.workbench)

def test_external_entry_removal_does_not_touch_external_data(tmp_path,monkeypatch):
    library=tmp_path/"library"
    library.mkdir()
    monkeypatch.setenv("VIVIAN_LIBRARY",str(library))
    host=LocalService(tmp_path/"workspace")
    try:
        studio=Studio(host.workbench)
        created=studio.request(dict(action="create",title="外部"))
        marker=Path(created["path"])/"Vivian.flow.json"
        data=marker.read_bytes()
        req=dict(action="unlink-external",path=created["path"],confirm=True)
        assert not studio.request(dict(req,path=str(host.workspace)))["ok"]
        assert not studio.request(dict(req,confirm=False))["ok"]
        assert studio.request(req)["ok"]
        assert Studio(host.workbench).request(dict(action="list"))["entries"][0]["unlisted"]
        assert marker.read_bytes()==data
        assert studio.request(dict(action="open",path=created["path"]))["ok"]
        assert not studio.request(dict(action="list"))["entries"][0].get("unlisted")
        assert marker.read_bytes()==data
    finally:
        close_workbench(host.workbench)
