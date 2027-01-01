"""Off-device capture lifecycle. No physical input, model, network or media files."""

from contextlib import nullcontext
from threading import Event, RLock
from types import SimpleNamespace
import time

import numpy as np
import pytest

from native_app import inspector_feed
from native_app.interaction import capture, face, listening, quick
from native_app.interaction.audio import DeviceError


def until(condition):
    deadline = time.monotonic() + 2
    while not condition():
        assert time.monotonic() < deadline
        time.sleep(.005)


@pytest.fixture
def panel(tmp_path, monkeypatch):
    events = []
    monkeypatch.setattr(inspector_feed, "sample", lambda ch, phase, **values: events.append((ch, phase, values)))
    monkeypatch.setattr(capture, "inputs", lambda: [dict(id=-1), dict(id=-2)])
    monkeypatch.setattr(quick, "inputs", capture.inputs)
    monkeypatch.setattr(capture, "lease", lambda name: nullcontext())
    monkeypatch.setattr(face, "lease", capture.lease)
    monkeypatch.setattr(face, "launch", lambda *_: pytest.fail("unexpected camera"))
    monkeypatch.setattr(capture, "packets", lambda *_: pytest.fail("unexpected device"))
    monkeypatch.setattr(listening.Utterance, "for_input", listening.Utterance)
    monkeypatch.setattr(listening, "write_wav", lambda *_: None)
    models = SimpleNamespace(root=tmp_path, prepare_asr=None, transcribe=lambda *a, **kw: "合成测试")
    player = SimpleNamespace(active=None, reference=None)
    speech = SimpleNamespace(player=player, schedule=lambda *a: None, status=lambda: dict(speaker=False))
    session = SimpleNamespace(lock=RLock(), cancelled=Event(), models=models, speech=speech,
                              host=SimpleNamespace(plugins=SimpleNamespace(room=SimpleNamespace(stage=None))),
                              flags={"gestures": False, "auto_send": False}, prefs={"pause_ms": 400}, hear=None)
    session.listener = listening.Listener(models, player, None, None, lambda *_: None)
    controls = quick.Controls(session)
    try:
        yield controls, events
    finally:
        controls.revoke(True)


def begin(controls, mode="dictate", device=-1):
    return controls.dispatch("capture.begin", dict(epoch=controls.epoch, confirm=True,
                             note="isolated", mode=mode, device=device))


def status(controls):
    return controls.dispatch("session.capabilities", {})


def test_no_voice_exits_dictation_and_releases_recognition_worker(panel, monkeypatch):
    controls, events = panel

    def silent(index, stop, enabled, trace):
        trace("Start")
        for _ in range(5):
            yield np.zeros(320, dtype=np.float32)
        while enabled() and not stop.wait(.005):
            yield None

    monkeypatch.setattr(capture, "packets", silent)
    token = begin(controls)["token"]
    until(lambda: status(controls)["meter"].get("samples") == 1600)
    controls.dispatch("capture.end", dict(token=token))
    until(lambda: status(controls)["meter"].get("error"))
    state = status(controls)
    assert state["meter"]["error"] == "silence"
    assert state["meter"]["mode"] == "off" and not state["token"]
    until(lambda: not any(t.is_alive() for t in controls.s.listener.threads))
    assert events == [
        ("capture", "start", dict(mode=1, reason=0, count=0)),
        ("capture", "running", dict(mode=1, reason=0, count=1)),
        ("capture", "failed", dict(mode=1, reason=8, count=5)),
    ]


@pytest.mark.parametrize(("error", "reason"), [
    (DeviceError("Open", 4), 2), (DeviceError("Open", 32), 5),
    (DeviceError("Open", 1), 4), (PermissionError("拒绝访问"), 3),
    (TimeoutError("first_frame"), 6), (DeviceError("AddBuffer", 7), 7),
    (DeviceError("Close", 1), 12),
])
def test_device_failure_then_shared_retry_and_stop(panel, monkeypatch, error, reason):
    controls, events = panel
    requested = []

    def stream(index, stop, enabled, trace):
        requested.append(index)
        if index == -1:
            raise error
        trace("Start")
        for _ in range(30):
            yield np.zeros(320, dtype=np.float32)
        stop.wait(1)

    monkeypatch.setattr(capture, "packets", stream)
    begin(controls, "live")
    until(lambda: not status(controls)["token"])
    meter = status(controls)["meter"]
    assert not meter["open"] and meter["reason"] == reason
    if isinstance(error, DeviceError):
        assert error.stage in meter["message"] and str(error.code) in meter["message"]
    assert requested == [-1]
    assert events[-1] == ("capture", "failed", dict(mode=2, reason=reason, count=0))
    token = begin(controls, "live", -2)["token"]
    until(lambda: status(controls)["meter"].get("samples") == 9600)
    controls.dispatch("capture.end", dict(token=token))
    assert requested == [-1, -2]
    assert [e[1] for e in events] == ["start", "failed", "start", "running", "stopped"]
    assert events[-1][2] == dict(mode=2, reason=0, count=30)


@pytest.mark.parametrize("outcome", ["empty", "asr", "interrupted", "ok"])
def test_dictation_completes_once_or_fails_closed_and_can_restart(panel, monkeypatch, outcome):
    controls, events = panel

    def stream(index, stop, enabled, trace):
        trace("Start")
        for _ in range(10):
            yield np.full(320, .1, dtype=np.float32)
        while enabled() and not stop.wait(.005):
            yield None

    def recognize(path, stop):
        if outcome == "asr":
            raise RuntimeError("private model path")
        if outcome == "interrupted":
            raise InterruptedError()
        return "" if outcome == "empty" else "合成测试"

    monkeypatch.setattr(capture, "packets", stream)
    controls.s.models.transcribe = recognize
    for _ in range(2):
        token = begin(controls)["token"]
        until(lambda: status(controls)["meter"].get("samples") == 3200)
        controls.dispatch("capture.end", dict(token=token))
        if outcome == "ok":
            until(lambda: status(controls)["ready"])
            for expected in [dict(kind="dictate", text="合成测试"), None]:
                assert controls.dispatch("capture.take", dict(token=token))["result"] == expected
            assert events[-1] == ("capture", "stopped", dict(mode=1, reason=0, count=10))
        else:
            until(lambda: not status(controls)["token"])
            reason = 9 if outcome == "empty" else 10
            assert events[-1] == ("capture", "failed", dict(mode=1, reason=reason, count=10))
            assert "private" not in status(controls)["meter"]["message"]
        assert status(controls)["meter"]["mode"] == "off"
        until(lambda: not any(t.is_alive() for t in controls.s.listener.threads))
        outcome = "ok"


class CameraProcess:
    """In-memory worker protocol only."""

    def __init__(self):
        import io
        import queue
        self.stdin = io.StringIO()
        self.lines = queue.Queue()
        self.stdout = self.rows()
        self.returncode = None

    def rows(self):
        while (line := self.lines.get(timeout=4)) is not None:
            yield line

    def wait(self, timeout):
        self.lines.put(None)
        self.returncode = 0
        return 0

    def poll(self):
        return self.returncode


def open_camera(controls, monkeypatch):
    import json
    from contextlib import nullcontext

    proc = CameraProcess()
    listing = SimpleNamespace(returncode=0, communicate=lambda timeout: (
        json.dumps([dict(id=0, name="synthetic", stamp="test")]), None))
    monkeypatch.setattr(face, "launch", lambda arg: nullcontext(listing) if arg == "list" else proc)
    assert controls.dispatch("face.devices", {})["devices"][0]["id"] == 0
    state = controls.dispatch("face.start", dict(epoch=controls.epoch, device=0, confirm=True,
                              greet=False, remote=False, note=""))
    assert state["active"] and not state["receiving"]
    return proc


def test_camera_first_report_and_stop_or_worker_failure(panel, monkeypatch):
    import json
    controls, events = panel
    for reason in (0, 7, 11):
        proc = open_camera(controls, monkeypatch)
        if reason != 11:
            for _ in range(4):
                proc.lines.put(json.dumps(dict(at=time.monotonic(), reliable=False, talking=False,
                                              event="", multiple=False)))
            until(lambda: status(controls)["camera"]["receiving"])
        if reason:
            proc.lines.put(json.dumps(dict(failure=reason)))
            until(lambda: not status(controls)["camera"]["active"])
            assert status(controls)["camera"]["reason"] == reason
        else:
            until(lambda: status(controls)["camera"]["frames"] == 4)
            controls.dispatch("face.stop", {})
        assert not status(controls)["camera"]["receiving"]
        expected = dict(mode=3, reason=reason, count=0 if reason == 11 else 4)
        if reason:
            expected.update(steps=1 if reason == 11 else 15, ms=status(controls)["camera"]["stage_ms"])
        assert events[-1] == ("capture", "failed" if reason else "stopped", expected)
    assert [e[1] for e in events] == ["start", "running", "stopped", "start", "running",
                                      "failed", "start", "failed"]


def test_cancel_drops_late_packet_and_fresh_capture_can_retry(panel, monkeypatch):
    controls, events = panel
    opened = Event()
    release = Event()

    def delayed(index, stop, enabled, trace):
        trace("Start")
        opened.set()
        release.wait(2)
        yield np.ones(320, dtype=np.float32)

    monkeypatch.setattr(capture, "packets", delayed)
    token = begin(controls, "live")["token"]
    assert opened.wait(1)
    controls.dispatch("capture.cancel", dict(token=token))
    assert not status(controls)["meter"]["open"]
    assert [e[1] for e in events] == ["start"]
    release.set()
    until(lambda: events[-1][1] == "stopped")
    assert not status(controls)["ready"]
    assert [e[1] for e in events] == ["start", "stopped"]


def test_active_stream_does_not_auto_reopen_when_source_ends(panel, monkeypatch):
    controls, events = panel
    calls = []
    def unplugged(index, stop, enabled, trace):
        calls.append(index)
        if len(calls) > 1:
            raise AssertionError("automatic reopen")
        trace("Start")
        yield np.zeros(320, dtype=np.float32)

    monkeypatch.setattr(capture, "packets", unplugged)
    begin(controls, "live")
    until(lambda: not status(controls)["token"])
    assert calls == [-1]
    assert events[-1] == ("capture", "failed", dict(mode=2, reason=7, count=1))


def test_unavailable_input_reports_failure_without_fallback(panel):
    controls, events = panel
    with pytest.raises(ValueError, match="设备"):
        begin(controls, "dictate", 9)
    assert not status(controls)["token"]
    assert events[-1] == ("capture", "failed", dict(mode=1, reason=1, count=0))


def test_console_start_failure_revokes_automatic_send(panel, monkeypatch):
    from native_app.interaction.commands import dispatch
    controls, events = panel
    s = controls.s
    s.controls, s.studio, s.desk = controls, None, None
    with pytest.raises(ValueError):
        dispatch(s, "listen.start", dict(confirm=True, mode="wake", wake="", note="isolated",
                                         auto_send=True, confirm_send=True))
    assert not status(controls)["auto"] and not s.note


@pytest.mark.parametrize(("start_error", "stage", "reason"), [(4, "Start", 2), (0, "Reset", 12)])
def test_winmm_keeps_first_failure_and_attempts_all_cleanup(panel, monkeypatch, start_error, stage, reason):
    import ctypes
    from native_app.interaction import audio
    actions = []

    def function(name, code):
        def fake(*args):
            actions.append(name)
            return code
        return fake

    functions = {"Open": 0, "PrepareHeader": 0, "AddBuffer": 0, "Start": start_error,
                 "Reset": 7, "UnprepareHeader": 0, "Close": 1}
    for name, code in functions.items():
        monkeypatch.setattr(ctypes.windll.winmm, "waveIn" + name, function(name, code))

    def packets(index, stop, enabled, trace):
        with audio.device(16000, [ctypes.create_string_buffer(640)], True, trace=trace):
            yield np.zeros(320, dtype=np.float32)

    monkeypatch.setattr(capture, "packets", packets)
    controls, events = panel
    begin(controls)
    until(lambda: not status(controls)["token"])
    assert status(controls)["meter"]["error"] == stage
    assert events[-1][2]["reason"] == reason
    assert actions[-3:] == ["Reset", "UnprepareHeader", "Close"]


def test_stop_reports_close_failure_instead_of_success(panel, monkeypatch):
    controls, events = panel
    def source(index, stop, enabled, trace):
        trace("Start")
        yield np.zeros(320, dtype=np.float32)
        stop.wait(1)
        raise DeviceError("Close", 1)

    monkeypatch.setattr(capture, "packets", source)
    token = begin(controls, "live")["token"]
    until(lambda: status(controls)["meter"].get("samples") == 320)
    controls.dispatch("capture.cancel", dict(token=token))
    assert events[-1] == ("capture", "failed", dict(mode=2, reason=12, count=1))
    assert status(controls)["meter"]["reason"] == 12
    assert not status(controls)["token"]


def test_wasapi_access_denied_keeps_native_code(panel, monkeypatch):
    from native_app.interaction.wasapi import _check
    controls, events = panel

    def denied(*args):
        _check(-2147024891)

    monkeypatch.setattr(capture, "packets", denied)
    begin(controls, "live", -2)
    until(lambda: not status(controls)["token"])
    meter = status(controls)["meter"]
    assert meter["reason"] == 3 and meter["code"] == 0x80070005
    assert "0x80070005" in meter["message"]
    assert events[-1] == ("capture", "failed", dict(mode=2, reason=3, count=0))


@pytest.mark.parametrize("hits", [0, 1, 2])
def test_face_frame_only_forwards_measured_aggregates(panel, monkeypatch, hits):
    import json
    controls, events = panel
    proc = open_camera(controls, monkeypatch)
    row = dict(at=time.monotonic(), reliable=False, talking=False, event="", multiple=hits>1,
               ms=1.25, hits=hits, dimension=52, score=.14, private="discard")
    proc.lines.put(json.dumps(row))
    until(lambda: status(controls)["camera"]["receiving"])
    values = dict(mode=3, reason=0, count=1, ms=1.25, hits=hits)
    if hits == 1:
        values.update(dimension=52, score=.14)
    assert events[-1] == ("capture", "running", values)
    controls.dispatch("face.stop", {})


def test_open_wait_is_visible_and_first_frame_budget_starts_after_driver(panel, monkeypatch):
    controls, events = panel
    clock = [100.]
    monkeypatch.setattr(listening, "time", SimpleNamespace(monotonic=lambda: clock[0]))
    opened, resume = Event(), Event()

    def blocked(index, stop, enabled, trace):
        clock[0] += 7.06
        opened.set()
        resume.wait(2)
        trace("Open")
        trace("Start")
        yield None
        yield np.ones(320, dtype=np.float32)
        stop.wait(1)

    monkeypatch.setattr(capture, "packets", blocked)
    token = begin(controls, "live")["token"]
    assert opened.wait(1)
    waiting = status(controls)["meter"]
    resume.set()
    assert waiting["opening_slow"] and "等待" in waiting["message"]
    assert not waiting["open"] and not waiting["error"]
    until(lambda: status(controls)["meter"].get("samples") == 320)
    controls.dispatch("capture.end", dict(token=token))
    assert [e[1] for e in events] == ["start", "running", "stopped"]


def test_face_stuck_on_first_read_reports_stage_without_claiming_frames(panel, monkeypatch):
    import json
    controls, events = panel
    proc = open_camera(controls, monkeypatch)
    proc.lines.put(json.dumps(dict(stage=11)))
    until(lambda: status(controls)["camera"].get("steps") == 11)
    info = status(controls)["camera"]
    assert not info["receiving"] and info["frames"] == 0
    assert "读取首帧" in info["message"] and info["stage_ms"] >= 0
    assert [e[1] for e in events] == ["start"]
    proc.lines.put(json.dumps(dict(failure=6)))
    until(lambda: not status(controls)["camera"]["active"])
    info = status(controls)["camera"]
    assert info["reason"] == 6 and info["steps"] == 11 and "读取首帧" in info["message"]
    assert events[-1] == ("capture", "failed", dict(mode=3, reason=6, count=0,
                                                   steps=11, ms=info["stage_ms"]))
