import pytest

from vivian_agent.workbench.api import WorkbenchService
from vivian_agent.workbench.agent_areas import areas
from vivian_agent.workbench.flow_layout import layout


@pytest.fixture
def setup(tmp_path):
    wb = WorkbenchService(tmp_path)
    ids = [wb.create_note({"title": title})["note"]["meta"]["id"] for title in "一二三"]
    return wb, ids, tmp_path / "agent_workspaces"


def assign(wb, ids, name, **kw):
    data = dict(ids=ids, name=name, **kw)
    preview = areas(wb, data)
    assert preview["ok"], preview
    result = areas(wb, dict(data, token=preview["token"], confirm=True), apply=True)
    assert result["ok"], result
    return result


def test_merge_and_duplicates(setup):
    wb, (a, b, c), root = setup
    wb.notes.write_tab(a, "context", "正文")
    for i, name in [(a, "A"), (b, "B")]:
        assign(wb, [i], name)
        (root/name/"test.md").write_text(name)
        (root/name/(name+".txt")).write_text("identical")
    result = assign(wb, [a, b], "A")
    assert result["duplicates"] >= 1 and result["renamed"] == 1
    assert (root/"A/test.md").read_text() == "A"
    assert (root/"A/test (2).md").read_text() == "B"
    assert not (root/"B").exists() and not (root/"A/B.txt").exists()
    assert (wb.workspace/result["backup"]/"originals/B/B.txt").exists()
    assert "正文" in (root/"A/笔记"/(a+".md")).read_text(encoding="utf8")
    assert wb.notes.read_meta(b)["agent_area"] == "A"
    assert not wb.notes.read_meta(c)["agent_area"]


def test_preview_changed_and_shared(setup):
    wb, (a, b, c), root = setup
    assign(wb, [a, b], "A")
    data = dict(ids=[a], name="新")
    token = areas(wb, data)["token"]
    assert not areas(wb, dict(data, token=token), apply=True)["ok"]
    (root/"A/n.txt").write_text("new")
    assert not areas(wb, dict(data, confirm=True, token=token), apply=True)["ok"]
    assert not (root/"新").exists()
    assert assign(wb, [a], "新")["shared"] == ["A"]
    assert (root/"A/n.txt").exists() and (root/"新/n.txt").exists()
    assert wb.notes.read_meta(b)["agent_area"] == "A"


def test_rollback(setup, monkeypatch):
    wb, (a, b, _), root = setup
    assign(wb, [a], "old")
    original = wb.notes.update_meta
    def fail(i, data):
        if i == max(a, b):
            raise OSError("test")
        return original(i, data)
    monkeypatch.setattr(wb.notes, "update_meta", fail)
    data = dict(ids=[a, b], name="new")
    assert not areas(wb, dict(data, confirm=True, token=areas(wb, data)["token"]), apply=True)["ok"]
    assert (root/"old").is_dir() and not (root/"new").exists()
    assert wb.notes.read_meta(a)["agent_area"] == "old"
    assert wb.notes.read_meta(b)["agent_area"] == ""


def test_guards_and_default(setup, monkeypatch):
    wb, ids, root = setup
    for name in ["../escape", "con", ".env", "a/b", ""]:
        assert not areas(wb, dict(ids=ids, name=name))["ok"]
    default = wb.workspace / "agent_workspace"
    default.mkdir()
    (default/"readme.txt").write_text("default")
    assign(wb, ids[:1], "新")
    assert not (root/"新/readme.txt").exists()
    assign(wb, ids[1:], "共享", import_default=True)
    assert (root/"共享/readme.txt").exists() and (default/"readme.txt").exists()
    with wb.notes.area_lock:
        assert not areas(wb, dict(ids=ids, name="新"))["ok"]
    monkeypatch.setattr(wb.zones, "enforce", lambda *a, **k: {"allowed":False})
    assert not areas(wb, dict(ids=ids, name="新"))["ok"]


def test_area_copy_returns_flat_meta(setup):
    from vivian_agent.workbench.project_folders import duplicate_note
    wb, (a, b, _), root = setup
    assign(wb, [a, b], "共用")
    copy = duplicate_note(wb, a)["note"]["meta"]
    assert copy["id"] != a and copy["agent_area"] == "共用"
    assert wb.notes.read_meta(copy["id"])["agent_area"] == "共用"


def test_layout(setup):
    wb, (a, b, _), _ = setup
    point = dict(x=1, y=2, s=1.2)
    layout(wb, dict(view=point, nodes={a:point, b:dict(point, s=8), "bad":point}))
    assert layout(wb) == dict(ok=True, view=point, nodes={a:point})
    assert not layout(wb, dict(view=dict(point, s=float("nan")), nodes={}))["ok"]
    assert layout(wb)["nodes"][a] == point
