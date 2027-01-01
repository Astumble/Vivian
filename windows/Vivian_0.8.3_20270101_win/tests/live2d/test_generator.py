"""Public regression, creation, execution and feedback boundaries. Synthetic inputs only."""
import time

import numpy as np
import pytest

from native_app import inspector_feed
from native_app.live2d.room import Room


@pytest.fixture
def room(tmp_path):
    engine = Room(tmp_path)
    engine.call("runtime.start")
    try:
        yield engine
    finally:
        engine.close()


def test_learns_continuous_controls_from_unseen_conditions():
    from native_app.live2d.generator import fit, predict

    model = fit(seed=933)
    info = model["info"]
    assert info["validation"] < 0.2 * info["initial_validation"]
    assert info["loss"] < info["initial_loss"] and info["grad"] > 0
    signal = [.5, .6, .8, .1, -.4, .1, .7, 0]
    a = predict(model, signal)
    b = predict(model, [*signal[:4], -.3, *signal[5:]])
    assert np.shape(a) == (17, 10)
    assert a == predict(model, signal)
    assert 0 < np.max(np.abs(np.subtract(a, b))) < .35
    assert a[0] == a[-1] == [0.0] * 10
    assert np.max(np.abs(a)) <= 1


def test_same_category_new_condition_changes_motion_and_echo(room, monkeypatch):
    events = []
    monkeypatch.setattr(inspector_feed, "sample", lambda *a, **kw: events.append((a, kw)))
    a = room.call("motion.perform", scene="think", valence=.15)
    b = room.call("motion.perform", scene="think", valence=.38)
    assert a["decision"]["action"] == b["decision"]["action"]
    assert len(a["frames"]) == len(b["frames"]) == 17
    assert a["frames"][8]["values"]["ParamMouthForm"] < b["frames"][8]["values"]["ParamMouthForm"]
    steps = [data for kind, data in events if kind == ("motion", "step") and data["opid"] == b["opid"]]
    assert all(len(s["inputs"]) == 12 and len(s["hidden"]) == 32 for s in steps)
    assert len(steps) == 3 and steps[1]["progress"] == .5
    assert [s["progress"] for s in steps if "trace" in s] == [.75]
    trace = steps[-1]["trace"]
    assert trace[0] == trace[-1] == 0 and len(trace) == 17
    assert [24 * x for x in trace] == pytest.approx([f["values"]["AngleX"] for f in b["frames"]])
    for i, step in zip((4, 8, 12), steps):
        assert trace[i] == pytest.approx(np.sin(np.pi*i/16) * step["controls"][0])
    assert b["frames"][8]["values"]["AngleX"] == pytest.approx(24 * steps[1]["controls"][0])
    assert not any(d.get("rendered") for _, d in events)
    ack = dict(view="panel", model="fish", generation=room.stage.generation,
               frame=1, receipt=b["receipt"], seq=b["seq"])
    assert room.stage.rendered(ack) and not room.stage.rendered(ack)
    assert [d for k, d in events if k == ("motion", "result")] == [
        dict(opid=a["opid"], rendered=0), dict(opid=b["opid"], rendered=1)]


SIGNAL = [.1, .6, .9, .25, -.4, .3, .5, 0]


def test_result_only_uses_complete_observed_ranges_on_the_matched_ticket(room, monkeypatch):
    results = []
    def observe(channel, phase, **values):
        if (channel, phase) == ("motion", "result"):
            results.append(values)
    monkeypatch.setattr(inspector_feed, "sample", observe)
    stage = room.stage
    b = room.call("motion.generate", signal=SIGNAL, play=True)
    ack = dict(view="panel", model="fish", generation=stage.generation,
               frame=7, receipt=b["receipt"], seq=b["seq"], frames=5, xmin=-2.1, xmax=1.)
    for change in [dict(frame=4), dict(frames=0), dict(frames=2.5), dict(frames=True),
                   dict(frames=9, frame=11), dict(xmin=2), dict(xmax=None), dict(xmin=False),
                   dict(xmax=float("nan")), dict(xmin=-181), dict(generation=-1), dict(view="pet")]:
        assert not stage.rendered({**ack, **change})
    assert not stage.rendered({k:v for k,v in ack.items() if k != "xmin"})
    assert not results
    assert stage.rendered(ack) and not stage.rendered(ack)
    assert results == [dict(rendered=1, opid=b["opid"], frames=5, xmin=-2.1, xmax=1.)]


def test_create_edit_crossfade_execute_and_reopen(room, tmp_path):
    clip = room.call("motion.generate", signal=SIGNAL, duration=2.4)
    points = clip["points"]
    assert clip["generator"] == "bundled"
    a = room.call("motion.create", title="山风", points=points, signal=SIGNAL, duration=2.4)
    points[8][0] = .9
    b = room.call("motion.create", title="转身", points=points, signal=SIGNAL, duration=2.)
    assert a["id"] != b["id"]
    arrangement = room.call("motion.arrange", title="相遇", items=[
        dict(clip=b["id"], speed=1., gain=.8, blend=0),
        dict(clip=a["id"], speed=1.2, gain=1., blend=.4)])
    assert arrangement["duration"] == pytest.approx(3.6)
    out = room.call("motion.execute", id=arrangement["id"])
    assert len(out["frames"]) > 32
    first_peak = min(out["frames"], key=lambda row: abs(row["time"]-1))
    assert first_peak["values"]["AngleX"] == pytest.approx(.9 * 24 * .8, abs=.4)
    assert out["frames"][-1]["time"] == pytest.approx(3.6)
    assert out["receipt"] > 0 and out["opid"] > clip["opid"]
    room.call("runtime.stop")
    other = Room(tmp_path)
    try:
        loaded = other.call("motion.read", id=b["id"])
        assert loaded["points"][8][0] == .9
        assert len(other.call("motion.library")["assets"]) == 3
    finally:
        other.close()


def test_training_needs_explicit_activation_and_reroutes_interactive_motion(room, monkeypatch):
    events = []
    monkeypatch.setattr(inspector_feed, "sample", lambda *k, **v: events.append((k,v)))
    base = room.call("motion.generate", signal=SIGNAL)
    points = base["points"]
    for i in range(1,16):
        points[i][0] = .95 * np.sin(i*np.pi/16).item()
    created = room.call("motion.create", title="弧线", points=points, signal=SIGNAL, duration=2)
    train = room.call("motion.train", clips=[created["id"]], seed=870)
    until = time.monotonic() + 30
    while time.monotonic() < until:
        job = room.call("task.status", task=train["task"])
        if job["status"] not in ("queued","running"):
            break
        time.sleep(.03)
    assert job["status"] == "done"
    info = job["result"]["info"]
    assert info["authored_loss"] < info["initial_authored"] * .4
    assert room.call("motion.library")["active"] == "bundled"
    room.call("motion.activate", id=job["result"]["id"])
    changed = room.call("motion.generate", signal=SIGNAL)
    assert changed["points"][8][0] > .45
    assert room.call("motion.perform", scene="greet")["decision"]["generator"] == changed["generator"]
    ticks = [v for k,v in events if k==("motion","train")]
    assert [r["steps"] for r in ticks] == [1, *range(60, 601, 60)]
    assert ticks[-1]["val"] == info["validation"]
    assert all(t["delta"] > 0 and np.hypot(*t["layers"]) == pytest.approx(t["grad"]) for t in ticks)
    assert ticks[-1]["steps"] == 600 and ticks[-1]["loss"] < ticks[0]["loss"]
    assert ticks[-1]["grad"] > 0 and ticks[-1]["progress"] == 1
    room.call("motion.activate", id="bundled")


def test_train_samples_match_real_updates_and_do_not_affect_weights(monkeypatch):
    from native_app.live2d import generator as gen

    plain = gen.fit(seed=891)
    vx, vy = gen._design(np.random.default_rng([712331, 7]), 768)
    scheduled = [1, *range(60, 601, 60)]
    loss_grad = gen._loss_grad
    expected, packets = [], []
    step = 0

    def flatten(arrays):
        return np.concatenate([a.ravel() for a in arrays])

    def observe(weights, x, y):
        nonlocal step
        step += 1
        loss, grads = loss_grad(weights, x, y)
        if step in scheduled:
            expected.append((weights, flatten(weights), loss, grads))
        return loss, grads

    def capture(channel, phase, **fields):
        if (channel, phase) == ("motion", "train"):
            weights, before, loss, grads = expected[-1]
            w, b, u, d = weights
            prediction = np.sin(np.pi*vx[:, 8:9]) * np.tanh(np.tanh(vx @ w + b) @ u + d)
            val = np.mean((prediction-vy)**2)
            delta = np.linalg.norm(flatten(weights)-before)
            layers = [np.linalg.norm(flatten(pair)) for pair in (grads[:2], grads[2:])]
            packets.append((fields, loss, val, delta, layers))

    monkeypatch.setattr(gen, "_loss_grad", observe)
    monkeypatch.setattr(inspector_feed, "sample", capture)
    measured = gen.fit(seed=891, opid=731)
    assert measured == plain
    assert [row["steps"] for row, *_ in packets] == scheduled
    for row, loss, val, delta, layers in packets:
        assert set(row) == {"opid", "steps", "loss", "grad", "progress", "val", "delta", "layers"}
        assert row["opid"] == 731 and row["progress"] == row["steps"] / 600
        assert row["loss"] == loss
        assert row["val"] == pytest.approx(val, rel=1e-12)
        assert row["delta"] == pytest.approx(delta, rel=1e-12)
        assert row["layers"] == pytest.approx(layers, rel=1e-12)
        assert row["grad"] == pytest.approx(np.hypot(*row["layers"]), rel=1e-12)


def test_invalid_curve_or_composition_fails_without_mutating_project(room):
    pairs = [
        ("motion.generate", dict(signal=[1]*7)),
        ("motion.generate", dict(signal=SIGNAL, duration=-1)),
        ("motion.create", dict(title="空", points=[[0]*10]*17, signal=SIGNAL, duration=2)),
        ("motion.read", dict(id="../wrong")),
        ("motion.arrange", dict(title="空", items=[])),
        ("motion.arrange", dict(title="错", items=[dict(clip="invalid", blend=-1)])),
        ("motion.train", dict(clips=["../invalid"])),
    ]
    for op, args in pairs:
        assert not room.request(dict(action="v1", op=op, args=args))["ok"]
    assert room.call("motion.library")["assets"] == []


def test_subscription_drops_expired_or_paused_observations(room, monkeypatch):
    """Numeric protocol isolation only. End-to-end uses the real affect module."""
    from native_app.live2d.reaction import Follow

    class Source:
        row = {}
        callback = None

        def subscribe(self, callback):
            self.callback = callback
            return lambda: setattr(self, "callback", None)

        def latest(self):
            return self.row

        def publish(self, row):
            self.row = row
            self.callback(row)

    source = Source()
    events = []
    monkeypatch.setattr(inspector_feed, "sample", lambda *a, **v: events.append((a,v)))
    follow = Follow(room, source)
    try:
        first = dict(opid=41, mask=4, valence=.6, arousal=.8, confidence=.9)
        source.publish(first)
        wait_for(lambda: room.stage.cues.get("affect", {}).get("opid"))
        a = room.stage.cues["affect"]
        assert any(k==("motion", "step") and d.get("parent")==41 for k,d in events)
        source.publish(dict(first, opid=42, valence=-.7))
        wait_for(lambda: room.stage.cues.get("affect", {}).get("opid") != a["opid"])
        assert room.stage.cues["affect"]["frames"] != a["frames"]
        source.publish({})
        wait_for(lambda: "affect" not in room.stage.cues)
        room.call("motion.pause", enabled=True)
        source.publish(dict(first, opid=43))
        time.sleep(.25)
        assert "affect" not in room.stage.cues
        room.call("motion.pause", enabled=False)
        source.publish(dict(first, opid=44, mask=2, valence=0))
        wait_for(lambda: "affect" in room.stage.cues)
    finally:
        follow.close()
    assert source.callback is None


def wait_for(predicate):
    deadline = time.monotonic() + 4
    while time.monotonic() < deadline:
        if predicate():
            return
        time.sleep(.01)
    raise AssertionError("expected live update")


def test_real_text_source_parent_and_expiry(room, monkeypatch):
    from native_app.interaction import affect

    events = []
    monkeypatch.setattr(inspector_feed, "sample", lambda *k, **v: events.append((k, v)))
    source = affect.observe_text("这次试验终于顺利成功了！")
    assert source["mask"] == 1
    wait_for(lambda: "affect" in room.stage.cues)
    cue = room.stage.cues["affect"]
    steps = [d for k, d in events if k == ("motion", "step") and d["opid"] == cue["opid"]]
    assert steps[1]["parent"] == source["opid"]
    assert steps[1]["inputs"][0] == pytest.approx(source["confidence"] * source["valence"])
    affect.reset()
    wait_for(lambda: "affect" not in room.stage.cues)
    room.drafts.change("text", "我好担心明天的实验。")
    wait_for(lambda: room.stage.cues.get("draft", {}).get("receipt"))
    cue = room.stage.cues["draft"]
    parent = affect.latest()["opid"]
    steps = [d for k, d in events if k == ("motion", "step") and d.get("parent") == parent]
    assert len(steps) == 3 and all(d["opid"] == cue["opid"] for d in steps)
    assert "affect" not in room.stage.cues
    room.call("motion.pause", enabled=True)
    assert not room.stage.cues
    room.call("runtime.stop")
    assert not affect.latest() and room.follow is None
