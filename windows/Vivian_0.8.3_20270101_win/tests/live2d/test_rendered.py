"""Real local classification and stage delivery contract. No device access or transcripts."""

import os
import sys
import time
from threading import Event

import pytest

from native_app import inspector_feed
from native_app.director import Director
from native_app.live2d.learning import ACTIONS
from native_app.live2d.room import Room


@pytest.mark.parametrize("platform,setting,expected", [
    ("win32", None, False), ("win32", "0", False), ("win32", "1", True),
    ("linux", None, False), ("linux", "1", True),
])
def test_process_compositing_preserves_webgl(monkeypatch, platform, setting, expected):
    from native_app.commercial import configure_renderer

    monkeypatch.setattr(sys, "platform", platform)
    monkeypatch.delenv("QT_QPA_PLATFORM", raising=False)
    monkeypatch.delenv("VIVIAN_LIVE2D_SOFTWARE_COMPOSITE", raising=False)
    if setting is not None:
        monkeypatch.setenv("VIVIAN_LIVE2D_SOFTWARE_COMPOSITE", setting)
    monkeypatch.setenv("QTWEBENGINE_CHROMIUM_FLAGS", "--single-process --mute-audio")
    configure_renderer()
    configure_renderer()
    flags = os.environ["QTWEBENGINE_CHROMIUM_FLAGS"].split()
    assert flags.count("--disable-gpu-compositing") == int(expected)
    assert "--disable-gpu" not in flags
    assert "--mute-audio" in flags and "--single-process" in flags


@pytest.mark.parametrize("platform,software", [
    ("windows", False), ("windows:darkmode=2", False), ("offscreen", True),
    ("offscreen:fontengine=freetype", True),
])
def test_renderer_matches_the_actual_qt_surface(monkeypatch, platform, software):
    from native_app.commercial import configure_renderer

    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.delenv("VIVIAN_LIVE2D_SOFTWARE_COMPOSITE", raising=False)
    monkeypatch.setenv("QT_QPA_PLATFORM", platform)
    monkeypatch.delenv("QTWEBENGINE_CHROMIUM_FLAGS", raising=False)
    configure_renderer()
    flags = os.environ["QTWEBENGINE_CHROMIUM_FLAGS"].split()
    assert flags.count("--disable-gpu-compositing") == int(software)
    assert "--disable-gpu" not in flags and "--single-process" in flags


@pytest.fixture
def stage(tmp_path, monkeypatch):
    events = []
    def collect(*keys, **values):
        if keys[0] == "stage":
            events.append((keys, values))

    monkeypatch.setattr(inspector_feed, "sample", collect)
    room = Room(tmp_path)
    room.call("runtime.start")
    try:
        yield room, events
    finally:
        room.close()


def wait_reaction(room, seconds=10):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        cue = room.stage.cues.get("draft", {})
        if cue.get("receipt"):
            return cue
        time.sleep(0.02)
    raise AssertionError("no semantic trajectory")


def test_draft_uses_motion_network_without_clobbering_turn(stage, monkeypatch):
    room, events = stage
    calls = []
    predict = room.brain.predict

    def observe(features):
        calls.append(tuple(features))
        return predict(features)

    monkeypatch.setattr(room.brain, "predict", observe)
    room.drafts.change("text", "星云试验终于全部完成了！")
    a = wait_reaction(room)
    assert a["action"] == ACTIONS.index("cheer")
    room.drafts.change("text", "刚听到雷声有点担心")
    b = wait_reaction(room)
    assert b["action"] == ACTIONS.index("comfort")
    assert calls[0] != calls[-1] and a["frames"] != b["frames"]
    assert "星云" not in str(a) and "雷声" not in str(b)
    assert not room.policy.last and not room.policy.turn
    assert not any(info["rendered"] for _, info in events)
    room.drafts.change("clear")
    assert "draft" not in room.stage.cues


def test_immediate_submit_reaches_paused_director_and_respects_opt_out(stage):
    room, _ = stage
    director = Director(None, room)
    room.drafts.change("typing")
    room.drafts.change("clear")
    director.observe("fast", "星环的颜色为什么会改变？")
    assert wait_reaction(room)["action"] == ACTIONS.index("ponder")
    assert not director.enabled
    room.drafts.change("clear")
    room.drafts.semantic = False
    before = room.drafts.revision
    director.observe("opt-out", "晚风吹过草原")
    assert room.drafts.revision == before


def test_render_result_requires_actual_receiver_and_fresh_ticket(stage):
    room, events = stage
    room.visible = True
    p = room.call("motion.perform", scene="greet")
    assert not events
    ack = dict(view="pet", model="fish", generation=room.stage.generation, frame=8,
               receipt=p["receipt"], seq=p["seq"])
    for wrong in (dict(view="panel"), dict(generation=17), dict(frame=0), dict(seq=p["seq"]-1)):
        assert not room.stage.rendered({**ack, **wrong})
    assert not events
    assert room.stage.rendered(ack)
    assert not room.stage.rendered(ack)
    assert events == [(("stage", "result"), {"action": 0, "rendered": 1})]
    room.call("motion.stop")
    q = room.call("motion.perform", scene="think")
    room.call("motion.stop")
    assert not room.stage.rendered({**ack, "receipt": q["receipt"], "seq": q["seq"]})
    assert events[-1] == (("stage", "result"), {"action": 1, "rendered": 0})


def test_send_promotes_existing_prediction_once_and_empty_field_does_not_erase_it(stage):
    room, _ = stage
    director = Director(None, room)
    words = "为什么有彩虹？"
    room.drafts.change("text", words)
    preview = wait_reaction(room)
    before = room.drafts.revision
    room.drafts.sending()
    room.drafts.empty()
    director.observe("first", words)
    director.observe("first", words)
    room.drafts.empty()
    assert room.drafts.revision == before
    assert wait_reaction(room)["opid"] == preview["opid"]
    assert set(room.stage.cues) == {"draft"}
    room.call("motion.stop", turn="first")
    assert not room.stage.cues


def test_submitted_only_is_opt_in_filters_before_truncation_and_is_scoped_to_stage(stage):
    room, _ = stage
    director = Director(None, room)
    room.drafts.semantic = False
    words = "为什么桥下的水这么清？"
    director.observe("off", words)
    assert not room.stage.cues
    assert room.call("motion.submissions", enabled=True)["submissions"]
    assert "motion.submissions" not in room.call("api.help")["methods"]
    room.drafts.change("text", words)
    rev = room.drafts.revision
    director.observe("private", "高度私密" + "云" * 230 + words)
    director.observe("personal", "synthetic@example.invalid")
    assert room.drafts.revision == rev and not room.stage.cues
    director.observe("ok", words)
    room.drafts.empty()
    room.drafts.change("typing")
    assert wait_reaction(room)["action"] == ACTIONS.index("ponder")
    assert not room.drafts.semantic and words not in str(room.stage.cues)
    assert room.call("motion.submissions", enabled=False)["submissions"] is False
    assert not room.stage.cues
    room.call("motion.submissions", enabled=True)
    room.call("runtime.stop")
    assert not room.call("runtime.start")["motion_submissions"]


def test_navigating_invalidates_inflight_and_late_submissions(stage, monkeypatch):
    room, events = stage
    director = Director(None, room)
    started, resume, done = Event(), Event(), Event()
    real = room.drafts.model.predict
    def blocked(text):
        started.set()
        resume.wait(3)
        try:
            return real(text)
        finally:
            done.set()
    monkeypatch.setattr(room.drafts.model, "predict", blocked)
    room.switch_context("a")
    director.observe("first", "为什么冬天会下雪？", note="a")
    assert started.wait(2)
    room.switch_context("b")
    rev = room.drafts.revision
    director.observe("late", "有点担心明天。", note="a")
    assert room.drafts.revision == rev
    resume.set()
    assert done.wait(10)
    assert not room.stage.cues and not events
    director.observe("second", "实验顺利完成了！", note="b")
    assert wait_reaction(room)["action"] == ACTIONS.index("cheer")


def test_undelivered_and_silent_are_not_rendered(stage):
    room, events = stage
    room.call("motion.perform", scene="quiet")
    assert events == [(("stage","result"), {"action": 7, "rendered": 0})]
    room.drafts.change("text", "终于做完了，但我一点也高兴不起来")
    assert wait_reaction(room)["action"] == ACTIONS.index("comfort")
    room.call("runtime.stop")
    assert events[-1][1]["rendered"] == 0


def test_followup_typing_waits_for_submitted_response_and_scene_switch_drops_queue(stage, monkeypatch):
    room, events = stage
    director = room.motion = Director(None, room)
    director.enabled = True
    room.switch_context("first")
    director.accept(dict(type="TurnStarted", turn_id="question", data={"agent": "vivian"}))
    assert not director.pending
    entered, resume = Event(), Event()
    predict = room.drafts.model.predict
    def busy(text):
        entered.set()
        resume.wait(3)
        return predict(text)
    monkeypatch.setattr(room.drafts.model, "predict", busy)
    director.observe("question", "为什么会有冰雹？", note="first")
    assert entered.wait(2)
    room.drafts.change("typing")
    room.drafts.change("text", "明天的活动有点担心。")
    resume.set()
    cue = wait_reaction(room)
    assert cue["action"] == ACTIONS.index("ponder")
    assert not events
    director.accept(dict(type="ApprovalRequested", turn_id="question", data={}))
    assert director.pending
    room.switch_context("second")
    director.accept(dict(type="TurnFinished", turn_id="question", data={"reason": "completed"}))
    time.sleep(.5)
    assert not director.pending and not room.stage.cues


def test_new_preview_after_first_submitted_window_is_not_lost(stage):
    room, _ = stage
    director = Director(None, room)
    director.observe("first", "天空为什么是蓝色？")
    room.drafts.change("text", "今天的演出终于成功了！")
    first = wait_reaction(room)
    assert first["action"] == ACTIONS.index("ponder")
    limit = time.monotonic() + 5
    while time.monotonic() < limit:
        second = wait_reaction(room)
        if second["opid"] != first["opid"]:
            assert second["action"] == ACTIONS.index("cheer")
            return
        time.sleep(.02)
    raise AssertionError("following draft not delivered")


def test_dead_pet_does_not_borrow_readiness_from_panel(stage):
    room, _ = stage
    room.visible = True
    room.stage.clients["panel"] = {"frames": 18, "seen": time.monotonic()}
    room.stage.clients["pet"] = {"frames": 0, "seen": time.monotonic()}
    assert not room.status()["ready"]
    room.stage.clients["pet"].update(frames=10,error="context-lost")
    assert not room.status()["ready"]
    room.stage.clients["pet"].update(error="", advanced=time.monotonic() - 3)
    assert not room.status()["ready"]


def test_open_request_does_not_imply_rendering(stage):
    room, _ = stage
    assert not room.call("pet.set", enabled=True)["ready"]


def test_stop_discards_inflight_draft(stage, monkeypatch):
    room, events = stage
    entered, resume, done = Event(), Event(), Event()
    predict = room.drafts.model.predict

    def delayed(text):
        entered.set()
        resume.wait(3)
        try:
            return predict(text)
        finally:
            done.set()

    monkeypatch.setattr(room.drafts.model, "predict", delayed)
    room.drafts.change("text", "春游的计划终于完成了！")
    assert entered.wait(1)
    room.call("motion.stop")
    resume.set()
    assert done.wait(10)
    assert not room.drafts.until
    assert not room.stage.cues and not events


def test_expiry_without_renderer_reports_once(stage):
    room, events = stage
    room.call("speech.sync", scene="think", duration=0.3, envelope=[0, 0])
    deadline = time.monotonic() + 2
    while not events and time.monotonic() < deadline:
        time.sleep(0.02)
    room.call("motion.stop")
    assert events == [(("stage", "result"), {"action": 1, "rendered": 0})]


def test_mouth_overlay_retains_pending_motion(stage):
    room, events = stage
    motion = room.call("motion.perform", scene="success", turn="abc")
    combined = room.call("speech.sync", duration=1, envelope=[0, 0.4, 0], turn="abc")
    assert not events
    assert combined["receipt"] == motion["receipt"]
    assert room.stage.rendered(dict(view="panel", model="fish", generation=room.stage.generation,
                                    frame=10, receipt=combined["receipt"], seq=combined["seq"]))
    assert events == [(("stage", "result"), {"action": 3, "rendered": 1})]
