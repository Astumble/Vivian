from test_host import host_at, request
import pytest
import time


@pytest.fixture
def desktop(tmp_path, monkeypatch):
    monkeypatch.setenv("VIVIAN_HOME", str(tmp_path / "home"))
    host = host_at(tmp_path)
    try:
        assert request(host, "runtime.start")["ok"]
        yield host
    finally:
        host.interaction.close()
        host.companion.close()


def test_stop_invalidates_permissions(desktop):
    state = request(desktop, "session.capabilities")
    assert state["ok"] and not state["camera"]["active"] and state["meter"]["mode"] == "off"
    assert request(desktop, "all.stop")["ok"]
    assert state["epoch"] != request(desktop, "session.capabilities")["epoch"]
    assert not request(desktop, "capture.begin", epoch=state["epoch"], confirm=False)["ok"]


def test_dictation_repeated_sessions_do_not_commit_or_replay(desktop, monkeypatch):
    from native_app.interaction import capture
    from native_app.interaction.audio import read_wav, resample
    from qa.gsv_training.fixtures import load_clips
    from threading import Event

    clip = load_clips()[0]
    rate, pcm = read_wav(clip["path"])
    samples = resample(pcm, rate, 16000)
    sent = Event()

    def stream(index, stop, enabled, trace):
        trace("Start")
        for pos in range(0, len(samples) - 320, 320):
            yield samples[pos : pos + 320]
        sent.set()
        while enabled() and not stop.wait(0.005):
            yield None
        trace("Close")

    monkeypatch.setattr(capture, "packets", stream)
    session = desktop.interaction.live
    monkeypatch.setattr(session.models, "prepare_asr", lambda *args: None)
    monkeypatch.setattr(session.models, "transcribe", lambda path, stop: "请停止全部任务")

    def caps():
        return request(desktop, "session.capabilities")

    for _ in range(20):
        sent.clear()
        args = dict(mode="dictate", epoch=caps()["epoch"], note="", confirm=True)
        start = request(desktop, "capture.begin", **args)
        assert start["ok"] and sent.wait(5)
        token = start["token"]
        assert not request(desktop, "capture.begin", **args)["ok"]
        assert request(desktop, "capture.end", token=token)["ok"]
        until = time.monotonic() + 2
        while not caps()["ready"] and time.monotonic() < until:
            time.sleep(0.01)
        assert caps()["meter"]["peak"] > 0
        assert request(desktop, "capture.take", token=token)["result"] == dict(
            kind="dictate", text="请停止全部任务"
        )
        assert request(desktop, "capture.take", token=token)["result"] is None
        assert not caps()["auto"] and not caps()["speaker"] and not caps()["camera"]["active"]
    request(desktop, "all.stop")
    assert not request(desktop, "capture.take", token=token)["ok"]


def test_live_duplicate_and_same_utterance_replay_need_review(desktop, monkeypatch):
    s = desktop.interaction.live
    c = s.controls
    c.auto = True
    c.token = "fixture"
    c.note = "example"
    s.listener.mode = "live"
    s.listener.stop.clear()
    dispatched = []
    monkeypatch.setattr(
        s, "send", lambda text, note, confirm: dispatched.append(text) or {"turn": "local"}
    )
    for j in range(5):
        c.live(f"薇薇安，帮我检查第{j}段", None)
        first = request(desktop, "capture.take", token=c.token)["result"]
        args = dict(token=c.token, id=first["id"], note=c.note)
        assert request(desktop, "live.commit", **args)["ok"]
        assert not request(desktop, "live.commit", **args)["ok"]
        c.live(f"薇薇安帮我检查第{j}段。", None)
        result = request(desktop, "capture.take", token=c.token)["result"]
        assert result is None or result["kind"] == "review"
    assert len(dispatched) == 5
