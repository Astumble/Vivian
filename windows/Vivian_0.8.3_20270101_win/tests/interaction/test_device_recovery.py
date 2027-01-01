"""B13/B14/B21 fault recovery using only an isolated packet source."""

from pathlib import Path
import time
import numpy as np
import pytest

from native_app.interaction import capture
from native_app.interaction.audio import DeviceError, read_wav, resample
from qa.gsv_training.fixtures import load_clips
from test_host import host_at, request


@pytest.fixture
def session(tmp_path, monkeypatch):
    monkeypatch.setenv("VIVIAN_HOME", str(tmp_path / "profile"))
    host = host_at(tmp_path)
    owner = capture.lease
    monkeypatch.setattr(capture, "lease", lambda kind: owner("qa-recovery-" + kind))
    try:
        assert request(host, "runtime.start")["ok"]
        s = host.interaction.live
        monkeypatch.setattr(s.models, "prepare_asr", lambda *args, **kwargs: None)
        yield host, s
    finally:
        host.interaction.close()
        host.companion.close()


def until(check):
    deadline = time.monotonic() + 4
    while not check() and time.monotonic() < deadline:
        time.sleep(0.01)
    assert check()


@pytest.mark.parametrize("failure", ["permission", "disconnect", "silence", "asr"])
def test_manual_capture_recovers_three_times(session, monkeypatch, failure):
    host, s = session
    rate, x = read_wav(Path(load_clips()[0]["path"]))
    audio = resample(x, rate, 16000)
    state = {"failure": failure}

    def packets(index, stop, enabled, trace):
        if state["failure"] == "permission":
            raise PermissionError("测试拒绝访问")
        trace("Start")
        if state["failure"] == "disconnect":
            raise DeviceError("AddBuffer", 7)
        body = np.zeros_like(audio) if state["failure"] == "silence" else audio
        for offset in range(0, len(body) - 320, 320):
            yield body[offset : offset + 320]
        while enabled() and not stop.wait(0.005):
            yield None
        trace("Close")

    def transcribe(*args, **kwargs):
        if state["failure"] == "asr":
            raise RuntimeError("模拟识别进程退出")
        return "恢复听写"

    monkeypatch.setattr(capture, "packets", packets)
    monkeypatch.setattr(s.models, "transcribe", transcribe)
    for turn in range(4):
        failed = state["failure"]
        epoch = s.controls.epoch
        started = request(host, "capture.begin", mode="dictate", note="", epoch=epoch, confirm=True)
        assert started["ok"]
        if failed not in ("disconnect", "permission"):
            until(lambda: s.listener.meter().get("samples", 0) > len(audio) - 640)
            assert request(host, "capture.end", token=started["token"])["ok"]
        if failed:
            until(lambda: bool(s.listener.meter().get("error")))
            if failed in ("disconnect", "permission"):
                until(lambda: not s.controls.token)
                assert s.listener.mode == "off" and s.controls.epoch != epoch
            else:
                assert s.listener.meter()["error"] == failed
            assert not s.controls.result and not s.listener.open
            state["failure"] = ""
        else:
            until(lambda: bool(s.controls.result))
            result = request(host, "capture.take", token=started["token"])
            assert result["result"] == dict(kind="dictate", text="恢复听写")
            assert request(host, "capture.take", token=started["token"])["result"] is None
        assert not s.controls.auto and not s.flags["read_aloud"] and not s.controls.camera.proc


def test_failed_send_disarms_and_retains_only_local_review(session, monkeypatch):
    host, s = session
    c = s.controls
    monkeypatch.setattr(s, "send", lambda *a: (_ for _ in ()).throw(ConnectionError("offline")))
    for j in range(5):
        c.token = "offline" + str(j)
        c.auto = True
        c.note = "isolated"
        s.listener.mode = "live"
        s.listener.stop.clear()
        c.live("薇薇安，解释这段话", None)
        report = request(host, "capture.take", token=c.token)["result"]
        opts = dict(note=c.note, token=c.token, id=report["id"])
        assert not request(host, "live.commit", **opts)["ok"]
        assert not c.auto and not c.pending
        assert not request(host, "live.commit", **opts)["ok"]
        assert request(host, "capture.take", token=c.token)["result"]["kind"] == "review"
        assert not c.result


def test_pause_before_commit_never_replays_or_resumes_desktop(session, monkeypatch):
    host, s = session
    c = s.controls
    sent = []

    def send(text, note, confirm):
        sent.append((text, note, confirm))
        return {"turn": str(len(sent))}

    monkeypatch.setattr(s, "send", send)
    monkeypatch.setattr(s.desk, "resume", lambda: pytest.fail("voice resumed desktop task"))
    for j in range(5):
        c.token = f"isolated-{j}"
        c.note = f"note-{j}"
        c.auto = True
        s.listener.mode = "live"
        s.listener.stop.clear()
        ticket = s.new(task="audio")
        c.live(f"薇薇安，解释第{j}节", None)
        item = request(host, "capture.take", token=c.token)["result"]
        opts = dict(id=item["id"], token=c.token, note=c.note)
        assert not request(host, "live.commit", **dict(opts, note="other"))["ok"]
        c.live("薇薇安，暂停一下", None)
        assert ticket.paused.is_set()
        assert not request(host, "live.commit", **opts)["ok"]
        assert len(sent) == j and not c.pending and c.quiet()
        assert request(host, "session.capabilities")["paused"]
        c.live("薇薇安，请解释这一章", None)
        assert not c.pending and not c.result
        c.live("薇薇安，继续", None)
        assert not c.paused and not ticket.paused.is_set()
        assert not request(host, "live.commit", **opts)["ok"]
        c.live(f"薇薇安，检查第{j}节", None)
        item = request(host, "capture.take", token=c.token)["result"]
        opts = dict(id=item["id"], token=c.token, note=c.note)
        assert request(host, "live.commit", **opts)["ok"]
        assert sent[-1] == (f"检查第{j}节", c.note, True)
        c.live(f"薇薇安，检查第{j}节", None)
        assert not c.pending and not c.result and len(sent) == j + 1
        c.live("薇薇安，看看下一段", None)
        opts["id"] = request(host, "capture.take", token=c.token)["result"]["id"]
        assert request(host, "capture.cancel", token=c.token)["ok"]
        assert not request(host, "live.commit", **opts)["ok"]
        assert not c.token and not c.auto and not c.camera.proc and len(sent) == j + 1
