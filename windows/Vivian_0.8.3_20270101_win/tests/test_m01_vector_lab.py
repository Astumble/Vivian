"""验证本轮显式输入的向量实验，拒绝任何文件数据库。"""
from contextlib import closing
import sqlite3
from uuid import uuid4

import pytest

from qa.M01.vector_lab.lab import Lab


@pytest.fixture
def empty(monkeypatch):
    connect = sqlite3.connect

    def memory_only(path, *args, **kwargs):
        assert str(path) == ":memory:"
        return connect(path, *args, **kwargs)

    monkeypatch.setattr(sqlite3, "connect", memory_only)
    frames = []
    with closing(Lab(None, frames.append)) as app:
        yield app, frames


@pytest.fixture
def live(empty):
    app, frames = empty
    query = "试验编号" + uuid4().hex[:6]
    app.load_candidates([query + "左侧", query + "右侧"])
    app.search(query)
    return app, frames


def test_empty_rejects_implicit_or_invalid_inputs(empty):
    app, frames = empty
    assert app.last is None and not frames
    with pytest.raises(ValueError):
        app.search(uuid4().hex)
    with pytest.raises(ValueError):
        app.add("", uuid4().hex)
    with pytest.raises(ValueError):
        app.load_candidates([" "])
    assert not frames


def test_hook_observes_bge_without_changing_search(live):
    app, frames = live
    query = frames[-1]["query"]
    app.monitor.enabled = False
    try:
        expected, _ = app.memory.recall(query, "")
    finally:
        app.monitor.enabled = True
    count = len(frames)
    hits = app.search(query)["hits"]
    assert hits == expected and hits
    assert len(frames) == count + 1
    frame = frames[-1]
    assert frame["query"] == query and frame["engine"] == "local-bge"
    assert len(frame["nodes"]) == 2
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
    assert after["query"] == start["query"]
    assert after["updates"] > 0 and len(changed) == len(original) + 1
    anchors = [n for n in after["nodes"] if n.get("comparison")]
    assert len(anchors) == 1
    assert anchors[0]["id"] == app.undo[-1]["anchor"]
    assert anchors[0]["title"].startswith("比较回合 · ")
    assert all(not n.get("comparison") for n in start["nodes"])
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
    archived = [n for n in restored["nodes"] if n.get("comparison")]
    assert len(archived) == 1 and archived[0]["id"] == anchors[0]["id"]
    assert archived[0]["title"].startswith("比较已撤销 · ")
    assert anchors[0]["title"].startswith("比较回合 · ")
    for n in restored["nodes"]:
        if n["id"] in original:
            assert n["pos"] == original[n["id"]]["pos"]
    app.add(start["query"], uuid4().hex[:6])
    assert len(frames[-1]["nodes"]) == len(original) + 2
    assert frames[-1]["kind"] == "写入并检索"
    assert all(frame["engine"] == "local-bge" for frame in frames)


def test_native_panel_and_observer_share_only_the_isolated_project(live):
    app, frames = live
    query = frames[-1]["query"]
    with closing(Lab(None, lambda f: None)) as other:
        with pytest.raises(ValueError):
            other.search(query)
        other.add(query, uuid4().hex[:6])
        outside = other.last["nodes"][0]["id"]
    app.linked({"action": "search", "query": query})
    assert frames[-1]["query"] == query
    assert frames[-1]["kind"] == "联动检索"
    anchor = app.linked(dict(action="turn", question=query, answer=uuid4().hex[:6]))
    links = app.linked(dict(action="sources", **anchor))["items"]
    with pytest.raises(ValueError):
        app.linked(dict(action="compare", **anchor, positive=links[1]["id"], negative=outside, confirm=True))
    result = app.linked(dict(action="compare", **anchor, positive=links[1]["id"],
                             negative=links[0]["id"], confirm=True))
    assert frames[-1]["undo"] == 1 and frames[-1]["kind"] == "联动反馈"
    app.linked(dict(action="retract", **anchor, event=result["event"], confirm=True))
    assert frames[-1]["undo"] == 0 and frames[-1]["kind"] == "联动撤销"
    assert outside not in {n["id"] for n in frames[-1]["nodes"]}
