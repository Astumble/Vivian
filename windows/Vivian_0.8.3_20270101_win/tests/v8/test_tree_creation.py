"""Project tree creation against fresh, local workspaces. Never opens a window."""
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

from native_app.studio import Studio, project_path
from vivian_agent.presentation.v1 import SPEC
from vivian_agent.workbench.api import WorkbenchService
from vivian_agent.workbench.project_folders import create_folder


@pytest.mark.parametrize("kind", ["chat", "note", "script"])
def test_create_in_folder_roundtrip(tmp_path: Path, kind: str) -> None:
    root = tmp_path / "workspace"
    wb = WorkbenchService(root)
    (root / "资料/草稿").mkdir(parents=True)
    body = dict(kind=kind, folder="资料/草稿", title="计划")
    result = wb.create_note(body)
    assert result["ok"]
    meta = result["note"]["meta"]
    assert meta["folder"] == body["folder"]
    assert WorkbenchService(root).read_note(meta["id"])["note"]["meta"]["folder"] == body["folder"]
    Draft202012Validator(SPEC["components"]["schemas"]["CreateNoteRequest"]).validate(body)
    assert wb.create_note({"title": "根目录"})["note"]["meta"]["folder"] == ""


def test_internal_data_and_invalid_parents_are_not_creation_targets(tmp_path: Path) -> None:
    wb = WorkbenchService(tmp_path / "workspace")
    root = wb.workspace
    for name in ("VivianLive2D", "native_app", "Flows", "资料/VivianLive2D", "BUILD"):
        (root / name).mkdir(parents=True)
    (root / "VivianLive2D/project.json").write_text("{}", encoding="utf8")
    (root / "资料/笔记.md").touch()
    names = {item["name"] for item in wb.list_files({})["entries"]}
    assert names == {"资料"}
    assert wb.list_files({"path": "资料/VivianLive2D"})["ok"]
    assert not wb.read_file({"path": "vivianlive2d/project.json"})["ok"]
    for path in ("..", "资料/../资料", "/资料", r"\资料", "D:/", "资料/U:", "资料/笔记.md",
                 "不存在", "native_app", ".fusion-workbench", "Flows", "vivianlive2d", "BUILD"):
        assert not wb.create_note(dict(kind="chat", folder=path))["ok"], path
        assert not create_folder(root, dict(parent=path, name="副本"))["ok"], path
    assert not wb.notes.ids()
    for name in ("VivianLive2D", "Flows", "Vivian.flow.json", "NUL.txt", ".", "..", "a/b", "a:b", ".隐藏"):
        assert not create_folder(root, dict(name=name))["ok"], name
    assert not wb.create_note(dict(kind="hive", folder="资料"))["ok"]


def test_flow_in_folder_survives_restart_without_recent_list(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root = tmp_path / "workspace"
    wb = WorkbenchService(root)
    studio = Studio(wb)
    monkeypatch.setattr("subprocess.Popen", lambda *_: pytest.fail("unexpected window"))
    assert create_folder(root, dict(name="111"))["ok"]
    assert create_folder(root, dict(name="图表", parent="111"))["ok"]
    for parent in ("", "111/图表"):
        body = dict(action="create-in-folder", parent=parent, title="3")
        result = studio.request(body)
        assert result["ok"] and "path" in result
        path = root / parent / "3"
        assert project_path(result["path"]) == path
        original = (path / "Vivian.flow.json").read_bytes()
        independent = WorkbenchService(path)
        assert independent.create_note(dict(title="独立内容"))["ok"]
        assert not studio.request(body)["ok"]
        assert not create_folder(root, dict(name="3", parent=parent))["ok"]
        assert (path / "Vivian.flow.json").read_bytes() == original
        assert len(WorkbenchService(path).notes.ids()) == 1
        rows = WorkbenchService(root).list_files(dict(path=parent))["entries"]
        assert [(v["name"], v["path"]) for v in rows if v["type"] == "project"] == [
            ("3", path.relative_to(root).as_posix())
        ]
        assert not wb.create_note(dict(folder=path.relative_to(root).as_posix()))["ok"]
    assert not wb.notes.ids()
    for title in ("../越界", "111", "A:目录", "COM1", "VivianLive2D", "  ", "字" * 81):
        assert not studio.request(dict(action="create-in-folder", parent="", title=title))["ok"]
    for parent in ("..", "/111", "111/图表/3", "不存在", ".fusion-workbench"):
        assert not studio.request(dict(action="create-in-folder", parent=parent, title="嵌套"))["ok"]
    assert not (tmp_path / "越界").exists()


def test_legacy_project_names_and_internal_storage(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from native_app.live2d.room import Room

    root = tmp_path / "workspace"
    wb = WorkbenchService(root)
    studio = Studio(wb)
    assert studio.request({"action": "list"})["title"] == "workspace"
    assert not (root / "Vivian.flow.json").exists()
    room = Room(root)
    try:
        assert room.stage is None and room.storage == root / "VivianLive2D"
        room.studio.request("character.create", character="tree-test")
        assert room.studio.file("tree-test").is_file()
        assert not wb.list_files(dict(path="VivianLive2D"))["ok"]
    finally:
        room.close()
    # Reject native window launches. Exercise the real legacy marker and catalog.
    calls = []
    monkeypatch.setattr("subprocess.Popen", lambda path, *a, **kw: calls.append(path))
    result = studio.request(dict(action="create", title="3", address=str(root)))
    assert result["ok"]
    saved = Path(result["path"])
    assert saved.name.startswith("3-") and not calls and result["title"] == "3"
    assert project_path(str(saved / "Vivian.flow.json")) == saved
    assert not (root / "3.flow.json").exists()
    assert studio.request(dict(action="list"))["entries"][0]["title"] == "3"
    assert not studio.request(dict(action="create-in-folder", title="3", parent=""))["ok"]
    assert not create_folder(root, dict(name="3"))["ok"]
    assert create_folder(root, dict(name="111"))["path"] == "111"
    assert (root / "111").is_dir()
    labels = [wb.create_note(dict(kind="chat", title="新对话"))["note"]["meta"] for _ in range(3)]
    assert len({n["id"] for n in labels}) == 3
    assert {n["title"] for n in labels} == {"新对话"}
    assert not (root / "新对话").exists()
    assert sorted(x["name"] for x in wb.list_files({})["entries"]) == ["111", "3"]


def test_existing_file_and_failed_creation_leave_workspace_intact(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root = tmp_path / "workspace"
    wb = WorkbenchService(root)
    studio = Studio(wb)
    (root / "文稿").mkdir()
    original = root / "文稿/说明.md"
    original.write_text("保留", encoding="utf8")
    payload = dict(action="create-in-folder", parent="文稿", title="说明.md")
    assert not studio.request(payload)["ok"]
    assert not create_folder(root, {"parent": "文稿", "name": original.name})["ok"]
    assert original.read_text(encoding="utf8") == "保留"

    def fail_rename(*args: object) -> None:
        raise PermissionError("test")

    with monkeypatch.context() as guarded:
        guarded.setattr(Path, "rename", fail_rename)
        assert not studio.request(dict(payload, title="临时图"))["ok"]
    assert list(original.parent.iterdir()) == [original]
    output = studio.request(dict(payload, title="图 A"))
    assert output["ok"]
    seen = []
    monkeypatch.setattr("subprocess.Popen", lambda path, *a, **kw: seen.append(path))
    assert studio.request(dict(action="open", path=str(root / "文稿/图 A/Vivian.flow.json")))["ok"]
    assert not seen, "opening a diagram must stay in the workspace window"
    assert not any(row["type"] == "project" for row in wb.list_files({})["entries"])
    assert len([row for row in wb.list_files({"path": "文稿"})["entries"] if row["type"] == "project"]) == 1
