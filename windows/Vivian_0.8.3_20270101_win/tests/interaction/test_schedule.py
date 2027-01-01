from qa.gsv_training.fixtures import load_clips
from pathlib import Path
import shutil
import threading
import time
import pytest

from test_host import request, host_at
from native_app.interaction.library import scope


@pytest.fixture
def panel(tmp_path, monkeypatch):
    monkeypatch.setenv("VIVIAN_HOME", str(tmp_path / "home"))
    host = host_at(tmp_path)
    try:
        assert request(host, "runtime.start")["ok"]
        s = host.interaction.live
        sample = load_clips()[0]
        inbox = s.wb.workspace / "VoiceInbox"
        inbox.mkdir()
        shutil.copyfile(sample["path"], inbox / "one.wav")
        (row,) = s.studio.ingest("one.wav", rights=True)
        s.studio.label(row["id"], sample["text"], "zh", "自然", True)
        s.studio.reference(row["id"])
        yield host, s, sample
    finally:
        host.interaction.close()
        host.companion.close()


def test_all_stop_discards_late_transcription(panel, monkeypatch):
    host, s, _ = panel
    clip = s.studio.current["reference"]
    started = threading.Event()
    release = threading.Event()
    finished = threading.Event()

    def delayed(path, lang, stop):
        started.set()
        release.wait(4)
        finished.set()
        return "不应覆盖审核"

    monkeypatch.setattr(s.models, "transcribe", delayed)
    assert request(host, "voice.transcribe", clip=clip)["ok"]
    assert started.wait(1)
    request(host, "all.stop")
    release.set()
    assert finished.wait(1)
    time.sleep(0.15)
    assert s.studio.current["reference"] == clip and s.studio.current["clips"][clip]["approved"]


def test_stage_binding_guards_manual_and_ongoing_playback(panel, monkeypatch):
    host, s, sample = panel
    assert not request(host, "voice.select", name="demo", binding="missing")["ok"]
    assert request(host, "voice.load")["ok"]
    assert request(host, "state.get")["stage"]["model"] == "fish"
    original = s.stage

    def other(op, **kwargs):
        return {"ok": True, "model": "different"} if op == "state.get" else original(op, **kwargs)

    t = s.new()
    s.speech.player.active = t
    s.speech.player.motion = t.turn
    monkeypatch.setattr(s, "stage", other)
    assert t.stop.wait(1)
    s.speech.player.active = None
    assert not request(host, "speech.say", text=sample["text"])["ok"]
    assert not request(host, "state.get")["output"]["busy"]


@pytest.mark.parametrize("case", ["exact", "other", "style", "turn", "preview"])
def test_manual_adopts_only_own_forecast(panel, monkeypatch, case):
    host, s, sample = panel
    engine = s.speech
    text = "我在听。"

    def render(text, path, *args, **kw):
        path.write_bytes(Path(sample["path"]).read_bytes())
        return {"status": "pass"}

    monkeypatch.setattr(engine, "_render", render)
    # Check ownership with known headroom. Exercise the real admission policy separately.
    monkeypatch.setattr(engine.budget, "sample", lambda: (4096, 0.1))
    monkeypatch.setattr(engine.net, "rank", lambda *args: [dict(text=text, score=0.9)])
    assert request(host, "settings.set", prediction=True)["ok"]
    assert request(host, "predict.prepare", query="你好", style="轻松")["ok"]
    original = s.timeline.current
    engine.speculation.result(2)
    assert engine.status()["queue"][0]["state"] == "ready"
    if case == "turn":
        s.new()
    assert request(
        host,
        "speech.say",
        text=text if case != "other" else "我没在听。",
        style="轻松" if case != "style" else "不同",
        version=s.studio.current["active"] if case == "preview" else None,
    )["ok"]
    until = time.monotonic() + 1.0
    while not engine.player.active and time.monotonic() < until:
        time.sleep(0.005)
    assert engine.player.active
    assert (s.timeline.current is original) == (case == "exact")
    assert engine.route == ("forecast" if case == "exact" else "local")
    assert not len(engine.forecasts)
    request(host, "speech.stop")


def test_batch_prepares_candidates_and_honors_stop(panel, monkeypatch):
    host, s, sample = panel
    engine = s.speech
    started = threading.Event()

    def render(text, path, settings, stopped, seed, **kw):
        assert kw["log"] and not kw.get("cloud")
        if text == "等一下。":
            started.set()
            while not stopped():
                time.sleep(0.01)
            raise InterruptedError()
        path.write_bytes(Path(sample["path"]).read_bytes())
        return engine.library.screen(
            scope(settings, "自然"), text, "自然", path, text, settings["ref"]["path"]
        )["quality"]

    monkeypatch.setattr(engine, "_render", render)
    assert not request(host, "batch.start", texts=["仅限本地"])["ok"]
    assert request(host, "batch.start", texts=[sample["text"], sample["text"], "等一下。"])["ok"]
    assert started.wait(10)
    assert not request(host, "batch.start")["ok"]
    assert request(host, "batch.stop")["ok"]
    engine.batch.future.result(1)
    info = request(host, "state.get")["output"]["batch"]
    assert info["total"] == 2 and info["status"] == "stopped"
    (row,) = engine.library.rows.values()
    assert row["approved"] is False and row["quality"]["status"] == "pass"
    assert not engine.player.active and s.timeline.current is None


@pytest.mark.parametrize("case", ["consent", "no-consent", "other-role", "stop"])
def test_slow_synthesis_is_fenced(panel, monkeypatch, case):
    host, s, sample = panel
    engine = s.speech
    key = scope(s.studio.snapshot(), "自然")
    sent = []
    played = []

    class LocalServer:
        def synthesize(self, k, text, path, consent):
            sent.append((k, text, consent))
            path.write_bytes(Path(sample["path"]).read_bytes())

    engine.cloud = LocalServer()
    engine.cloud.key = key if case != "other-role" else "unbound"

    def stalled(*args, stop, **kw):
        deadline = time.monotonic() + 0.7
        while not stop() and time.monotonic() < deadline:
            time.sleep(0.005)
        raise InterruptedError()

    monkeypatch.setattr(engine.models, "synthesize", stalled)
    monkeypatch.setattr(engine.models, "transcribe", lambda *args: sample["text"])
    monkeypatch.setattr(engine, "_play", lambda *args: played.append(args[-1]) or True)
    engine.local_budget = 0.12
    t = s.new()
    start = time.monotonic()
    engine.say(t, sample["text"], cloud_consent=case != "no-consent")
    if case == "stop":
        time.sleep(0.04)
        engine.cancel()
    engine.job.result(10)
    if case == "consent":
        assert sent == [(key, sample["text"], True)] and played == [sample["text"]]
        assert engine.route == "cloud"
    else:
        assert sent == played == []
        if case != "stop":
            assert time.monotonic() - start > 0.65


def test_optional_generation_skipped_under_pressure(panel, monkeypatch):
    host, session, _ = panel
    engine = session.speech
    monkeypatch.setattr(engine.budget, "sample", lambda: (512, 0.1))
    monkeypatch.setattr(engine.net, "rank", lambda *a: pytest.fail("No work should be scheduled"))
    assert request(host, "settings.set", prediction=True)["ok"]
    assert request(host, "predict.prepare", query="你好", style="轻松")["ok"]
    assert engine.speculation is None and engine.budget.report["limit"] == 0
    assert not engine.player.active and not engine.forecasts
