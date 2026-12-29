"""Batch controls, scoped search and training progress on the local v1 API."""

import time
from threading import Event

import pytest
from native_app.interaction import predict
from native_app.interaction.library import scope
from test_host import request
import test_schedule

panel = test_schedule.panel


def test_prediction_report_published_after_load(monkeypatch, tmp_path):
    net = predict.Predictor(tmp_path)
    load = predict.np.load
    seen = []

    def during(*a, **kw):
        seen.append(net.report)
        return load(*a, **kw)

    monkeypatch.setattr(predict.np, "load", during)
    report = net.fit()
    assert seen == [{}] and net.report == report and net.net


def test_long_second_stage_keeps_first_stage_measurements(panel, monkeypatch):
    from native_app import gsv_training

    host, s, _ = panel

    def fixture(output, clips, *, progress, **kwargs):
        progress(dict(stage="sovits", loss=2.75, epoch=1, step=1))
        for step in range(1, 106):
            progress(dict(stage="gpt", loss=1 / step, epoch=1, step=step))
        raise InterruptedError()

    monkeypatch.setattr(gsv_training, "train", fixture)
    row = dict(id="sample", profile="fish", params={}, losses=[], changes={})
    s.studio._train(row, [])
    series = row["losses"]
    assert len(series) == 101
    assert series[0] == dict(stage="sovits", value=2.75, step=1, epoch=1)
    assert series[1]["step"] == 6 and series[-1]["step"] == 105


def add_row(s, n, status="pass", approved=False, role=None):
    key = s.studio.snapshot(identity_only=True)
    if role:
        key["profile"] = role
    item = str(n)
    row = dict(
        id=item,
        text=f"测试 Hello {n}。",
        scope=scope(key, "轻松"),
        style="轻松",
        file="private.wav",
        digest="hidden",
        approved=approved,
        quality=dict(status=status),
    )
    s.speech.library.rows[item] = row
    return row


def test_query_before_paging_and_profile_boundary(panel):
    host, s, _ = panel
    for n in range(27):
        add_row(s, n, approved=True)
    add_row(s, 27, status="review")
    add_row(s, 28, status="reject")
    add_row(s, 29, role="other")
    r = request(host, "library.page", page=1, query=" HELLO ", status="approved")
    assert r["ok"] and r["total"] == 27 and [x["id"] for x in r["rows"]] == ["2", "1", "0"]
    assert not any("file" in row or "digest" in row for row in r["rows"])
    assert request(host, "library.page", query="hello", status="pending")["total"] == 2
    assert request(host, "library.page", status="review")["rows"][0]["id"] == "27"
    assert request(host, "library.page", query="不存在")["total"] == 0
    assert not request(host, "library.page", status="wrong")["ok"]
    for action in ("listen", "check", "approve", "regenerate"):
        assert not request(host, "library." + action, item="29")["ok"]


def test_regenerate_bypasses_approved_cache_and_keeps_prior_row(panel, monkeypatch):
    host, s, _ = panel
    engine = s.speech
    old = add_row(s, 1, approved=True)
    before = old.copy()
    calls = []
    monkeypatch.setattr(engine.library, "match", lambda *a: pytest.fail("must bypass cache"))

    def render(text, path, settings, stopped, seed, **kwargs):
        calls.append((text, path, seed, kwargs))
        return {"status": "pass"}

    monkeypatch.setattr(engine, "_render", render)
    s.flags["read_aloud"] = True
    assert request(host, "library.regenerate", item="1")["ok"]
    engine.batch.future.result(2)
    assert len(calls) == 1 and calls[0][0] == old["text"]
    assert calls[0][1].name != old["file"] and calls[0][2] not in (31, 32)
    assert calls[0][3] == dict(log=True, style="轻松") and old == before
    assert not s.batch_notice and not engine.player.active and engine.job is None
    old["scope"] = "[]"
    assert not request(host, "library.regenerate", item="1")["ok"]


@pytest.mark.parametrize("action", ["resume", "stop", "new", "switch"])
def test_boundary_pause_reprioritize_and_cancel(panel, monkeypatch, action):
    host, s, _ = panel
    batch = s.speech.batch
    started, release = Event(), Event()
    calls = []

    def render(text, *args, **kw):
        calls.append(text)
        started.set()
        release.wait(3)
        return {"status": "pass"}

    monkeypatch.setattr(s.speech, "_render", render)
    assert request(host, "batch.start", texts=["甲。", "乙。", "丙。"])["ok"]
    try:
        assert started.wait(1)
        task = batch.status()["id"]
        assert not request(host, "batch.pause", task="stale")["ok"]
        assert request(host, "batch.pause", task=task)["ok"]
        assert batch.status()["status"] == "pausing"
        assert not request(host, "batch.next", task=task, text="未加入")["ok"]
        assert request(host, "batch.next", task=task, text="丙。")["ok"]
    finally:
        release.set()
    end = time.monotonic() + 1
    while batch.status()["status"] != "paused" and time.monotonic() < end:
        time.sleep(0.01)
    state = batch.status()
    assert state["status"] == "paused" and state["pending"] == ["丙。", "乙。"]
    assert calls == ["甲。"] and not state["current"]
    if action == "new":
        s.new()
    elif action == "switch":
        assert request(host, "voice.select", name="second", binding="fish")["ok"]
    else:
        assert request(host, "batch." + action, task=task)["ok"]
    batch.future.result(2)
    assert calls == (["甲。", "丙。", "乙。"] if action == "resume" else ["甲。"])
    assert not request(host, "batch.resume", task=task)["ok"]
    if action == "switch":
        assert not batch.status()["rows"] and not batch.status()["pending"]
