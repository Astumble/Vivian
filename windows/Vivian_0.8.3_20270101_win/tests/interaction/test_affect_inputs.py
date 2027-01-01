"""Feed only synthetic PCM, observations and control events into local modules."""
import json
from pathlib import Path
from threading import Event
import time

import numpy as np
import pytest

from native_app.interaction import affect, affect_model, audio, capture, face, listening
from native_app.interaction.face_signal import Tracker
from test_capture_lifecycle import panel, begin, status, until, open_camera


@pytest.fixture(autouse=True)
def clear():
    affect.reset()
    yield
    affect.reset()


def pcm():
    rate, data = audio.read_wav(Path("reports/gsv_training/samples/fixture-01.wav"))
    data = audio.resample(data, rate, 16000)
    return data[:len(data)//320*320].reshape(-1, 320)


def test_real_silero_on_synthetic_fixture_and_no_energy_only_estimate():
    from native_app.gsv_training.voicing import Detector

    rows = []
    for detector in (None, Detector()):
        vad = listening.Utterance(400, detector)
        vad.prosody = affect_model.Prosody(rows.append)
        for sample in pcm():
            vad.feed(sample)
        if detector is None:
            assert not rows
    valid = [r for r in rows if r is not None]
    assert len(valid) > 2 and all(r.valid(2) and r.valence is None for r in valid)
    assert max(r.arousal for r in valid) - min(r.arousal for r in valid) > .02
    for _ in range(30):
        vad.feed(np.zeros(320, dtype=np.float32))
    assert rows[-1] is None


def test_real_vad_through_capture_and_stop(panel, monkeypatch):
    from native_app.gsv_training.voicing import Detector

    controls, events = panel
    samples = pcm()
    warmed = []
    detector = Detector()
    monkeypatch.setattr(listening.Utterance, "for_input", lambda pause: listening.Utterance(pause, detector))
    controls.s.speech.schedule = lambda *args: warmed.append(status(controls)["meter"]["samples"])

    def packets(index, stop, enabled, trace):
        trace("Start")
        for sample in samples:
            yield sample
            if affect.latest():
                stop.wait(2)
                return

    monkeypatch.setattr(capture, "packets", packets)
    token = begin(controls, "live")["token"]
    until(lambda: affect.latest())
    assert affect.latest()["mask"] == 2 and warmed == [320]
    controls.dispatch("capture.cancel", dict(token=token))
    assert not affect.latest()


def test_fused_stream_with_real_local_text_and_voice_then_independent_stops(panel, monkeypatch):
    from native_app.gsv_training.voicing import Detector
    from native_app.interaction.attention import Drafts

    controls, _ = panel
    controls.observe = lambda *_: None
    proc = open_camera(controls, monkeypatch)
    detector = Detector()
    samples = pcm()

    def stream(index, stop, enabled, trace):
        trace("Start")
        for sample in samples:
            yield sample
            if affect.latest().get("mask", 0) & 2:
                stop.wait(3)
                return

    monkeypatch.setattr(capture, "packets", stream)
    monkeypatch.setattr(listening.Utterance, "for_input", lambda pause: listening.Utterance(pause, detector))
    arrived = Event()
    drafts = Drafts(lambda kind: arrived.set() if kind not in ("typing", "") else None)
    try:
        drafts.change("text", "我的心情很好，今天一直在笑")
        assert arrived.wait(4) and affect.latest()["mask"] == 1
        token = begin(controls, "live")["token"]
        until(lambda: affect.latest().get("mask") == 3)
        proc.lines.put(json.dumps(dict(at=time.perf_counter(), reliable=True, front=True,
                            talking=False, multiple=False, quality=.83, event="front",
                            expression=[.2, .55], hits=1, dimension=52)))
        until(lambda: affect.latest().get("mask") == 7)
        fused = affect.latest()
        assert len(fused["probabilities"]) == 3 and "voice_val" not in fused
        controls.dispatch("face.stop", {})
        assert affect.latest()["mask"] == 3
        controls.dispatch("capture.cancel", dict(token=token))
        assert affect.latest()["mask"] == 1
        drafts.change("clear")
        assert not affect.latest()
    finally:
        drafts.close()


def test_denial_never_starts_asr(panel, monkeypatch):
    controls, _ = panel
    prepared = []
    controls.s.speech.schedule = lambda *args: prepared.append(True)

    def denied(*_):
        raise PermissionError()
        yield

    monkeypatch.setattr(capture, "packets", denied)
    begin(controls)
    until(lambda: not status(controls)["token"])
    assert status(controls)["meter"]["reason"] == 3
    assert not prepared and not affect.latest()


def test_camera_quality_loss_stale_and_recovery(panel, monkeypatch):
    controls, events = panel
    proc = open_camera(controls, monkeypatch)
    controls.observe = lambda *_: None

    def send(**fields):
        row = dict(reliable=True, front=True, multiple=False, talking=False, event="front",
                   quality=.88, at=time.perf_counter(), hits=1, dimension=52, expression=[.8, .4])
        row.update(fields)
        proc.lines.put(json.dumps(row))

    send()
    until(lambda: status(controls)["camera"]["receiving"])
    assert status(controls)["camera"]["reliable"] and affect.latest()["mask"] == 4
    assert "expression" not in controls.camera.snapshot()
    for i, invalid in enumerate((dict(multiple=True), dict(front=False), dict(hits=0),
                                 dict(quality=.5), dict(reliable=False), dict(expression=None))):
        send(**invalid)
        until(lambda: status(controls)["camera"]["frames"] >= 2 + 2*i)
        assert not affect.latest() and not status(controls)["camera"]["reliable"]
        send()
        until(lambda: affect.latest())
    send(at=time.perf_counter()-3)
    until(lambda: status(controls)["camera"]["dropped"])
    assert not affect.latest()
    send()
    until(lambda: affect.latest())
    controls.dispatch("face.stop", {})
    assert not affect.latest()


def test_camera_model_coefficients_require_reliable_single_front():
    tracker = Tracker()
    weights = {k + side: .02 for k in ("mouthSmile", "mouthFrown", "cheekSquint",
                "browOuterUp", "eyeWide") for side in ("Left", "Right")}
    weights.update(browInnerUp=.04, mouthSmileRight=.8, mouthSmileLeft=.8)
    for _ in range(2):
        assert affect_model.face_expression(tracker.feed(smile=.8), weights) is None
    observation = tracker.feed(smile=.8)
    v, a = affect_model.face_expression(observation, weights)
    assert v > .4 and 0 < a < 1
    weights.update(mouthSmileLeft=0., mouthSmileRight=0., mouthFrownLeft=.7, mouthFrownRight=.7)
    assert affect_model.face_expression(observation, weights)[0] < -.3
    assert affect_model.face_expression(tracker.feed(count=2), weights) is None
    assert affect_model.face_expression(observation, {}) is None


def test_slow_recognizer_is_distinct_from_a_stalled_microphone(panel):
    controls, _ = panel
    listener = controls.s.listener
    listener.mode = "dictate"
    listener.stats = dict(samples=3200, message="识别中", recognizing=time.monotonic()-4)
    pending = listener.meter()
    assert "本机识别" in pending["message"] and "秒" in pending["message"]
    assert pending["asr_wait"] >= 4 and "opening_slow" not in pending
    assert "recognizing" not in pending
    listener.mute()
    assert "asr_wait" not in listener.meter()


def test_fast_entry_does_not_request_unrelated_status(panel):
    from native_app.interaction.host import Host
    from types import SimpleNamespace

    controls, _ = panel
    host = Host(None, SimpleNamespace(request=lambda job: dict(items=[dict(id="live2d", enabled=True)])), None)
    host.live = controls.s
    host.live.studio = host.live.desk = None
    host.live.controls = controls
    host.live.status = lambda: pytest.fail("full project and speech library read on fast entry")
    reply = host.request(dict(version=1, op="runtime.start", args=dict(capabilities=True)))
    assert reply["ok"] and reply["epoch"] == controls.epoch and not reply["camera"]["active"]
    assert reply["meter"]["mode"] == "off" and "logs" not in reply


@pytest.mark.parametrize("code", [0x80070005, -2147024891])
def test_permission_denied_does_not_recommend_a_different_backend(code):
    error = OSError("access denied")
    error.hresult = code
    reason, message = capture.input_failure(error, True, False)
    assert reason == 3 and "0x80070005" in message and "WinMM" not in message


def test_switch_drops_old_observations_without_playing_them_back(panel):
    controls, _ = panel
    camera = affect.Source(4)
    before = time.monotonic()
    camera.put(affect.Signal(.2, .1, .7))
    controls.dispatch("capture.clear", {})
    camera.put(affect.Signal(.9, .8, .7), before)
    assert not affect.latest()
    camera.put(affect.Signal(-.7, .2, .6))
    assert affect.latest()["valence"] < 0
    controls.revoke(True)
    assert affect.latest() == {}


def test_clear_devices_keeps_authorization_voice_and_face_transport(panel, monkeypatch):
    controls, _ = panel
    controls.observe = lambda *_: None
    proc = open_camera(controls, monkeypatch)
    proc.lines.put(json.dumps(dict(at=time.perf_counter(), reliable=True, front=True, quality=.9,
                                   talking=True, multiple=False, event="front", hits=1,
                                   expression=[.2, .3], dimension=52)))
    until(lambda: affect.latest().get("mask") == 4)

    def packets(index, stop, enabled, trace):
        trace("Start")
        while not stop.wait(.01):
            yield np.zeros(320, dtype=np.float32)

    monkeypatch.setattr(capture, "packets", packets)
    token = begin(controls, "live")["token"]
    until(lambda: status(controls)["meter"].get("samples", 0) > 0)
    controls.auto = True
    before = status(controls)
    lips = controls.camera.lips
    with pytest.raises((PermissionError, ValueError)):
        controls.dispatch("capture.clear", dict(mode="live"))
    assert affect.latest()["mask"] == 4
    assert controls.dispatch("capture.clear", {}) == {}
    assert not affect.latest()
    after = status(controls)
    assert after["camera"]["receiving"] and not after["camera"]["reliable"]
    assert controls.camera.lips == lips and proc is controls.camera.proc
    for field in ("auto", "speaker", "token", "epoch", "note", "paused"):
        assert before[field] == after[field]
    assert after["token"] == token and after["meter"]["open"]
    until(lambda: status(controls)["meter"]["samples"] > before["meter"]["samples"])


def test_failed_enumeration_clears_previous_devices(panel, monkeypatch):
    controls, _ = panel
    controls.camera.available = [dict(id=0, stamp="stale")]

    def unavailable(*args):
        raise ValueError("unavailable")

    monkeypatch.setattr(face, "launch", unavailable)
    with pytest.raises(ValueError):
        controls.dispatch("face.devices", {})
    assert not controls.camera.available


def test_offscreen_dock_with_real_host_and_synthetic_streams(panel, monkeypatch):
    """JS → native dispatch → real VAD. No actual mic, camera, ASR, logs or networking."""
    import subprocess
    from contextlib import nullcontext
    from types import SimpleNamespace
    from native_app.gsv_training.voicing import Detector
    from native_app.interaction.host import Host
    from test_capture_lifecycle import CameraProcess

    controls, _ = panel
    host = Host(None, SimpleNamespace(request=lambda job: dict(items=[dict(id="live2d", enabled=True)])), None)
    host.live = controls.s
    host.live.studio = host.live.desk = None
    host.live.controls = controls
    host.live.halt = lambda emergency: controls.revoke(emergency)
    controls.observe = lambda *_: None
    samples = pcm()

    def packets(index, stop, enabled, trace):
        trace("Start")
        for sample in samples:
            yield sample
            if affect.latest():
                stop.wait(4)
                return

    proc = CameraProcess()
    listed = SimpleNamespace(returncode=0, communicate=lambda timeout: (
        json.dumps([dict(id=0, name="synthetic", stamp="test")]), None))
    monkeypatch.setattr(face, "launch", lambda arg: nullcontext(listed) if arg == "list" else proc)
    monkeypatch.setattr(capture, "packets", packets)
    monkeypatch.setattr(listening.Utterance, "for_input", lambda pause: listening.Utterance(pause, Detector()))
    node = Path("node_modules/node-win-x64/bin/node.exe").resolve()
    script = Path(__file__).with_name("affect_dock.mjs")
    observed = []
    with subprocess.Popen([node, script], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                          text=True, encoding="utf8", creationflags=subprocess.CREATE_NO_WINDOW) as child:
        try:
            for line in child.stdout:
                job = json.loads(line)
                op, args = job["op"], job["args"]
                if op == "capture.begin":
                    assert not args["automatic"] and not args["speaker"]
                if op == "face.start":
                    assert not args["greet"] and not args["remote"]
                reply = host.request(job)
                assert reply["ok"], op
                if op == "capture.begin":
                    until(lambda: affect.latest().get("mask") == 2)
                    observed.append(args["mode"])
                    reply = dict(status(controls), ok=True)
                elif op == "face.start":
                    proc.lines.put(json.dumps(dict(at=time.perf_counter(), reliable=False, talking=False,
                                                  event="", multiple=False, front=False, hits=0)))
                    until(lambda: status(controls)["camera"]["receiving"])
                    observed.append("face")
                    assert not affect.latest()
                elif op in ("capture.cancel", "all.stop"):
                    assert not affect.latest()
                child.stdin.write(json.dumps(reply) + "\n")
                child.stdin.flush()
            assert child.wait(timeout=3) == 0
            assert observed == ["dictate", "live", "face"]
        finally:
            if child.poll() is None:
                child.kill()
