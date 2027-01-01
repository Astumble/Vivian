"""In-process synthetic checks. No devices, project data, or receiver required."""
from threading import Event
import time

import pytest
from native_app.interaction import affect
from native_app.interaction.affect_model import Signal


@pytest.fixture(autouse=True)
def clean():
    affect.reset()
    yield
    affect.reset()


def test_first_draft_finishes_with_the_actual_input_not_the_fit_batch(monkeypatch):
    from native_app.interaction import affect_model as model
    from native_app.interaction.attention import Intent

    model._fit.cache_clear()
    encoder = model.encoder()
    original = encoder.encode
    sizes = []

    def tracked(items):
        sizes.append(len(items))
        return original(items)

    monkeypatch.setattr(encoder, "encode", tracked)
    Intent().predict("今天终于成功啦")
    assert sizes[-1] == 1 and sizes.count(1) == 1


def test_local_unseen_text_and_no_raw_content():
    positive = affect.observe_text("我现在好开心，笑得停不下来")
    negative = affect.observe_text("我今天特别沮丧，心情糟透了")
    neutral = affect.observe_text("明天中午十二点在大厅集合")
    assert positive["text_val"] > .25 and negative["text_val"] < -.25
    assert abs(neutral["text_val"]) < .25
    assert positive["opid"] < negative["opid"] < neutral["opid"]
    assert neutral["mask"] == 1 and affect.latest() == neutral
    assert len(neutral["inputs"]) == 3
    neutral["inputs"].clear()
    assert len(affect.latest()["inputs"]) == 3
    assert all(type(x) in (float, int, list) for x in affect.latest().values())
    assert affect.observe_text("") == {}


def test_unseen_neutral_requests_do_not_trigger_large_swings():
    values = [abs(affect.observe_text(text)["text_val"]) for text in (
        "把表格转换成两列", "本周报表已经打印", "屋外的温度是多少", "车厢有六十个座位",
        "会议将在四点开始", "把这条消息移到上面", "从北门走到教室", "书包是蓝色的",
    )]
    assert max(values) < .2 and sum(values)/len(values) < .1


def test_fit_stationarity_and_separate_synthetic_holdout():
    import numpy as np
    from native_app.interaction import affect_model as model

    x, prior, weights = model._fit()
    y = np.array([(v, a) for v, a, group in model._EXAMPLES for _ in group.split("|")])
    kernel = (x @ x.T)**3
    residual = kernel @ weights + prior - y
    gradient = 2 * kernel @ (residual + .08 * weights)
    assert x.shape == (64, 512) and np.linalg.norm(gradient) < 1e-9
    groups = ["这份礼物让我好感动|我整个人都乐开怀了|能有这种结果我非常欣慰|我今天心情很好|回家真好真惬意|我简直欣喜若狂|特别享受这次旅行|我开心极了还想再玩一次",
        "考试失利让我痛心不已|我有点心烦，不想开口|我很忧虑接下来的日子|真是伤透了心|好委屈呀想大哭一场|今天的事让我很愤怒|外面好黑，我不敢走|想到那件事我就有点不安",
        "请查一下最近的公交站|把光标移到最后|该怎么打开预览面板|过几天要坐高铁|柜子里放了三盒彩笔|明天早晨十点见|一条河流经过这座城市|文件的格式是文本"]
    counts = []
    for j, group in enumerate(groups):
        texts = group.split("|")
        assert not set(texts).intersection(s for _, _, g in model._EXAMPLES for s in g.split("|"))
        v = np.array([model.expression(p).valence for p in model.encoder().encode(texts)])
        counts.append(int(np.sum(v > .15 if j == 0 else v < -.15 if j == 1 else abs(v) <= .15)))
    assert min(counts) >= 6 and sum(counts) >= 22


def test_drafts_publish_before_action_and_revoke_late_result():
    from native_app.interaction.attention import Drafts, Intent

    kinds = []
    called, paused, released = Event(), Event(), Event()

    class Slow(Intent):
        def predict(self, text):
            kind = super().predict(text)
            if kinds:
                paused.set()
                released.wait(2)
            return kind

    def publish(kind):
        if kind and kind != "typing":
            kinds.append((kind, affect.latest()))
            called.set()

    drafts = Drafts(publish, Slow())
    try:
        drafts.change("text", "今天真是太愉快了！")
        assert called.wait(3)
        assert kinds[0][1]["mask"] == 1
        drafts.change("text", "听到这个消息我感到难过")
        assert paused.wait(2)
        drafts.change("clear")
        released.set()
    finally:
        released.set()
        drafts.close()
    assert len(kinds) == 1 and not affect.latest()


def test_missing_sources_and_conflict():
    voice = affect.Source(2)
    face = affect.Source(4)
    voice.put(Signal(None, .8, .7))
    only = affect.latest()
    assert only["mask"] == 2 and "voice_val" not in only and "text_val" not in only
    assert only["valence"] == 0 and only["arousal"] == pytest.approx(.8)
    face.put(Signal(.9, .35, .9))
    assert affect.latest()["valence"] == pytest.approx(.9)
    mixed = affect.observe_text("我今天特别沮丧，心情糟透了")
    assert mixed["mask"] == 7 and len(mixed["inputs"]) == 8
    assert sum(mixed["probabilities"]) == pytest.approx(1.)
    assert mixed["text_val"] < mixed["valence"] < mixed["face_val"]
    assert mixed["hidden"][-1] > .2
    face.close()
    assert affect.latest()["mask"] == 3 and "face_val" not in affect.latest()
    voice.close()
    assert affect.latest()["mask"] == 1


def test_expiry_notifies_without_polling_and_consumer_cannot_block_capture():
    entered, release, expired = Event(), Event(), Event()

    def sink(row):
        if row:
            entered.set()
            release.wait(2)
        else:
            expired.set()

    cancel = affect.subscribe(sink)
    try:
        source = affect.Source(2)
        source.put(Signal(None, .1, .5))
        assert entered.wait(1)
        start = time.monotonic()
        source.put(Signal(None, .8, .7))
        assert time.monotonic() - start < .15
        release.set()
        assert expired.wait(1.4) and affect.latest() == {}
    finally:
        release.set()
        cancel()


def test_switch_barrier_survives_an_immediate_new_sample():
    seen = []
    entered, release, received = Event(), Event(), Event()

    def sink(row):
        seen.append(row.get("mask", 0))
        if len(seen) == 1:
            entered.set()
            release.wait(2)
        elif row:
            received.set()

    cancel = affect.subscribe(sink)
    try:
        voice = affect.Source(2)
        voice.put(Signal(None, .5, .7))
        assert entered.wait(1)
        affect.clear_devices()
        voice.put(Signal(None, .8, .9))
        release.set()
        assert received.wait(1)
        assert seen == [2, 0, 2]
    finally:
        release.set()
        cancel()
        voice.close()


def test_draft_motion_never_precedes_its_signal_with_a_busy_subscriber(monkeypatch):
    from native_app import inspector_feed

    waiting, resume, done = Event(), Event(), Event()
    packets = []
    delivered = []

    def slow(row):
        delivered.append(row.get("opid"))
        if len(delivered) == 1:
            waiting.set()
            resume.wait(3)
        elif row:
            done.set()

    def record(channel, phase, **values):
        if channel == "affect":
            packets.append((phase, values.get("opid")))

    monkeypatch.setattr(inspector_feed, "sample", record)
    cancel = affect.subscribe(slow)
    try:
        first = affect.publish_text(affect.text_revision(), Signal(.6, .5, .8))
        assert waiting.wait(1)
        packets.clear()
        second = affect.publish_text(affect.text_revision(), Signal(-.5, .3, .8))
        assert first["opid"] != second["opid"]
        # This is the synchronous read used to generate the draft's motion.
        current = affect.latest()
        assert current["opid"] == second["opid"]
        assert packets == [("stopped", None), ("update", current["opid"])]
        resume.set()
        assert done.wait(1)
        assert delivered == [first["opid"], None, second["opid"]]
        assert packets == [("stopped", None), ("update", current["opid"])]
    finally:
        resume.set()
        cancel()


def test_monitor_receives_only_current_numeric_fields_and_stop(monkeypatch):
    from native_app import inspector_feed

    notifications = []
    ready, done = Event(), Event()

    def record(channel, phase, **values):
        if channel == "affect" and (phase == "update" or ready.is_set()):
            notifications.append((phase, values))
            (ready if phase == "update" else done).set()

    monkeypatch.setattr(inspector_feed, "sample", record)
    snapshot = affect.observe_text("这真是一个美好的早晨")
    assert ready.wait(1)
    affect.reset()
    assert done.wait(1)
    assert notifications == [("update", snapshot), ("stopped", {})]
    assert set(snapshot) == {"opid", "valence", "arousal", "confidence", "mask", "text_val",
                             "inputs", "hidden", "probabilities"}
    for value in snapshot.values():
        if isinstance(value, list):
            assert len(value) <= 64 and all(type(x) in (int, float) for x in value)
        else:
            assert type(value) in (int, float)


def test_reset_invalidates_delayed_text_and_disconnected_stream():
    ticket = affect.text_revision()
    old = affect.Source(4)
    old.put(Signal(.2, .3, .6))
    affect.reset()
    affect.publish_text(ticket, Signal(.9, .8, .7))
    assert affect.latest() == {}
    current = affect.Source(4)
    current.put(Signal(-.4, .1, .9))
    old.put(Signal(.9, .9, .9))
    old.close()
    assert affect.latest()["face_val"] == pytest.approx(-.4)
    current.put(Signal(float("nan"), .1, .8))
    assert affect.latest() == {}
