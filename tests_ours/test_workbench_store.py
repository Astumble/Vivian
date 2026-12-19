"""
存储层测试：md 是唯一真相、外部改可见、删目录、graph.json 可重建。

所属层：测试（tests_ours）。
"""

from __future__ import annotations

from pathlib import Path

import pytest

from vivian_agent.shared.errors import WorkbenchError
from vivian_agent.workbench.api import WorkbenchService
from vivian_agent.workbench.notes import NoteStore


def _service(tmp_path: Path) -> WorkbenchService:
    """建一个隔离的工作区，返回工作台门面。"""
    workspace = tmp_path / "ws"
    workspace.mkdir()
    return WorkbenchService(workspace, host_url="http://127.0.0.1:9")


def test_create_writes_five_real_files(tmp_path: Path) -> None:
    """新建笔记落 5 个真实文件（meta + 三份 md + plugins）。"""
    service = _service(tmp_path)
    note = service.create_note({"title": "A 笔记"})["note"]
    directory = tmp_path / "ws" / ".fusion-workbench" / "nodes" / note["meta"]["id"]
    assert sorted(item.name for item in directory.iterdir()) == ["context.md", "log.md", "meta.json", "plugins.json", "task.md"]
    assert note["tabs"]["task"].startswith("# A 笔记")


def test_md_is_truth_external_edit_visible(tmp_path: Path) -> None:
    """外部编辑器改 task.md 后，下一次 read 立刻看到（不做内存缓存，R3.3）。"""
    service = _service(tmp_path)
    note_id = service.create_note({"title": "B"})["note"]["meta"]["id"]
    file = tmp_path / "ws" / ".fusion-workbench" / "nodes" / note_id / "task.md"
    file.write_text("# 外部改的内容\n", encoding="utf-8")
    assert service.read_note(note_id)["note"]["tabs"]["task"] == "# 外部改的内容\n"


def test_append_log_never_overwrites(tmp_path: Path) -> None:
    """log.md 只追加：两次 append 后旧内容仍在。"""
    service = _service(tmp_path)
    note_id = service.create_note({"title": "C"})["note"]["meta"]["id"]
    service.patch_note(note_id, {"append_log": "first"})
    service.patch_note(note_id, {"append_log": "second"})
    log = service.read_note(note_id)["note"]["tabs"]["log"]
    assert log.index("first") < log.index("second")


def test_delete_removes_directory_and_edges(tmp_path: Path) -> None:
    """删除 = 真删目录；同时清掉悬空箭头。"""
    service = _service(tmp_path)
    a = service.create_note({"title": "A"})["note"]["meta"]["id"]
    b = service.create_note({"title": "B"})["note"]["meta"]["id"]
    service.create_edge({"from": a, "to": b, "mode": "manual"})
    result = service.delete_note(a)
    assert result["ok"] is True
    assert result["removed_edges"] == 1
    assert not (tmp_path / "ws" / ".fusion-workbench" / "nodes" / a).exists()
    assert service.read_note(a)["ok"] is False
    assert service.edges.list() == []


def test_max_notes_limit(tmp_path: Path) -> None:
    """超过 30 篇必须拒绝（R4.3 的性能上限，先按估计值）。"""
    store = NoteStore(tmp_path / ".fusion-workbench")
    for index in range(30):
        store.create(title=f"n{index}")
    with pytest.raises(WorkbenchError):
        store.create(title="one-too-many")


def test_graph_json_is_rebuildable(tmp_path: Path) -> None:
    """删掉 graph.json 后 GET /api/graph 能由三份真相完整重建（R3.4）。"""
    service = _service(tmp_path)
    a = service.create_note({"title": "A"})["note"]["meta"]["id"]
    b = service.create_note({"title": "B"})["note"]["meta"]["id"]
    service.create_edge({"from": a, "to": b, "mode": "manual"})
    first = service.graph()["graph"]
    graph_file = tmp_path / "ws" / ".fusion-workbench" / "graph.json"
    assert graph_file.is_file()
    graph_file.unlink()
    second = service.graph()["graph"]
    assert second["stats"] == {"notes": 2, "edges": 1, "zones": 1, "zoneMissing": 0}
    assert first["nodes"] == second["nodes"]
