"""只用本地隔离项目验证实时监测，不连接桌面用户数据。"""
from pathlib import Path
from tempfile import TemporaryDirectory

import pytest

from qa.M01.vector_lab.lab import Lab, SAMPLE_QUERY, WORK
from vivian_agent.application.memory_v7.semantic import semantic_registry
from vivian_agent.extensions.agents.vivian import memory_for


@pytest.fixture
def live(monkeypatch):
    with TemporaryDirectory(dir=WORK / "qa/M01/vector_lab") as tmp:
        root = Path(tmp)
        monkeypatch.setenv("VIVIAN_HOME", str(root / "data"))
        monkeypatch.setenv("VIVIAN_LEARN", "0")
        for key in ("VIVIAN_SHARED_PROJECTS", "VIVIAN_LEARNING_PROJECTS"):
            monkeypatch.delenv(key, raising=False)
        frames = []
        app = Lab(root, frames.append)
        try:
            app.seed()
            yield app, frames
        finally:
            app.close()


def test_hook_observes_a_separate_vivian_reader_without_changing_search(live):
    app, frames = live
    query = "机器人表面涂什么颜色？"
    normal = memory_for(app.home, app.wb.workspace, registry=semantic_registry(app.model))
    expected, _ = normal.recall(query, "")
    count = len(frames)
    other = memory_for(app.home, app.wb.workspace, registry=app.wb.memory_registry)
    hits, _ = other.recall(query, "")
    assert hits == expected and hits
    assert len(frames) == count + 1
    frame = frames[-1]
    assert frame["query"] == query and frame["engine"] == "local-bge"
    assert len(frame["nodes"]) >= 40
    assert [h["id"] for h in frame["hits"]] == [h["id"] for h in hits]
    for hit in hits:
        item = next(p for p in frame["nodes"] if p["id"] == hit["id"])
        assert item["cos"] == pytest.approx(hit["routes"]["personal"], abs=1e-6)
        assert len(item["raw"]) == len(item["pos"]) == 3


def test_real_comparison_moves_personal_points_only_and_retraction_restores_them(live):
    app, frames = live
    start = frames[-1]
    original = {n["id"]: n for n in start["nodes"]}
    ids = [hit["id"] for hit in start["hits"]]
    with pytest.raises(ValueError):
        app.compare(ids[0], ids[0])
    app.compare(ids[1], ids[0])
    after = frames[-1]
    changed = {n["id"]: n for n in after["nodes"]}
    assert after["kind"] == "反馈" and after["undo"] == 1
    assert after["query"] == SAMPLE_QUERY
    assert after["updates"] > 0 and len(changed) == len(original) + 1
    assert len(after["learning"]) == 1
    step = after["learning"][0]
    assert step["loss"] == pytest.approx(.25 - step["before"])
    assert step["remaining"] == pytest.approx(max(0, .25 - step["after"]))
    assert step["remaining"] < step["loss"] and 0 < step["grad"] <= 1.00001
    assert 0 < step["delta"] <= .15001
    for key in ids[:2]:
        assert changed[key]["delta"] > 0 and changed[key]["pos"] != original[key]["pos"]
        assert changed[key]["prev"] == original[key]["pos"]
        assert changed[key]["raw"] == original[key]["raw"]
    assert changed[ids[1]]["cos"] > original[ids[1]]["cos"]
    app.retract()
    restored = frames[-1]
    assert restored["kind"] == "撤销" and restored["undo"] == restored["updates"] == 0
    assert not restored["learning"]
    for n in restored["nodes"]:
        if n["id"] in original:
            assert n["pos"] == original[n["id"]]["pos"]
    app.add("风铃号的涂装", "风铃号是银白色。")
    assert len(frames[-1]["nodes"]) == len(original) + 2
    assert frames[-1]["kind"] == "入库"
    assert all(frame["engine"] == "local-bge" for frame in frames)


def test_native_panel_and_observer_share_only_the_isolated_project(live):
    app, frames = live
    private = memory_for(app.home, app.wb.workspace, registry=app.wb.memory_registry)
    private.record("local", "仅限本地", "不显示")
    second = memory_for(app.home, app.wb.workspace.parent / "other", registry=app.wb.memory_registry)
    second.record("outside", "周报排版", "外部项目")
    count = len(frames)
    second.recall("周报排版", "")
    assert len(frames) == count
    query = "周报怎么排版？"
    app.linked({"action": "search", "query": query})
    assert frames[-1]["query"] == query
    assert frames[-1]["kind"] == "联动检索"
    anchor = app.linked(dict(action="turn", question=query, answer="有两个选择。"))
    links = app.linked(dict(action="sources", **anchor))["items"]
    result = app.linked(dict(action="compare", **anchor, positive=links[1]["id"],
                             negative=links[0]["id"], confirm=True))
    assert frames[-1]["undo"] == 1 and frames[-1]["kind"] == "联动反馈"
    app.linked(dict(action="retract", **anchor, event=result["event"], confirm=True))
    assert frames[-1]["undo"] == 0 and frames[-1]["kind"] == "联动撤销"
    assert not {"local", "outside"} & {n["id"] for n in frames[-1]["nodes"]}
