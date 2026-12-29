"""Replay synthesized speech into Vivian's capture buffers, through a real desktop turn.

No physical input, keyboard reads, speaker, outside model, or user files. Only
the device endpoints and the conversational provider are test fixtures. Speech
recognition, endpointing, synthesis, decisions, host, memory and Cubism run here.
"""
# ruff: noqa: E402 - configure a private disposable desktop project before app imports

from contextlib import contextmanager
import ctypes
import json
from pathlib import Path
import sys
import tempfile
from threading import Lock
import time
from types import SimpleNamespace

import numpy as np

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
AREA = ROOT / "reports/gsv_training"
INPUTS = AREA / "dialogue-g46_ciel"
STUDIO = AREA / "studio-hbv6csfa"
sys.path[:0] = [str(HERE)] + [str(ROOT / p) for p in ("tests", "harness/python/sdk/tests")]
from av_check import Trace, correlate, seed
from pytest import MonkeyPatch
from test_commands_runtime import _ModelServer, _Completion
from test_workbench import configure
from native_app.commercial import _desktop_handler
from native_app.clients import install
from native_app.interaction import listening, audio
from vivian_agent.service import LocalService
from vivian_agent.bootstrap.workspace import close_workbench


class Buffers:
    """The real capture worker reads from its usual eight slots at 20 ms intervals."""

    def __init__(self):
        self.lock = Lock()
        self.queue = None
        self.index = 0
        self.frames = 0

    @contextmanager
    def device(self, rate, buffers, record=False):
        assert rate == 16000 and record and all(len(b) == 640 for b in buffers)
        headers = [audio.Header(ctypes.addressof(b), len(b)) for b in buffers]

        def recycle(op, source, size):
            assert op == "AddBuffer" and size == ctypes.sizeof(audio.Header)
            ctypes.cast(source, ctypes.POINTER(audio.Header)).contents.flags = 0

        with self.lock:
            assert self.queue is None
            self.queue = list(zip(buffers, headers))
            self.index = 0
        try:
            yield recycle, headers
        finally:
            with self.lock:
                self.queue = None

    def write(self, row):
        with self.lock:
            assert len(row) == 320
            # An emergency command can close capture while the next 20 ms of
            # trailing silence is being scheduled. Never feed a closed stream.
            if self.queue is None:
                return False
            buf, head = self.queue[self.index]
            if head.flags:
                return False
            buf.raw = audio.pcm(row)
            head.used = 640
            head.flags = 1
            self.frames += 1
            self.index = (self.index + 1) % len(self.queue)
            return True

    def install(self, env):
        def forbidden(*args, **kwargs):
            raise AssertionError("离线复验禁止实际音频设备")

        # Replace before listener construction. The hold button supplies the only PTT signal.
        no_keys = SimpleNamespace(user32=SimpleNamespace(GetAsyncKeyState=lambda *args: 0))
        env.setattr(
            listening,
            "c",
            SimpleNamespace(
                windll=no_keys,
                create_string_buffer=ctypes.create_string_buffer,
                byref=ctypes.byref,
                sizeof=ctypes.sizeof,
            ),
        )
        env.setattr(listening, "device", self.device)
        env.setattr(audio, "device", forbidden)
        env.setattr(audio.Speaker, "__enter__", forbidden)


class StageDisplay:
    def __init__(self, app, room):
        self.app = app
        self.room = room

    def wait(self, probe, timeout=12):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            self.app.processEvents()
            value = probe()
            if value:
                return value
            time.sleep(0.002 if timeout <= 12 else 0.015)
        raise TimeoutError(f"条件未达到，行号 {probe.__code__.co_firstlineno}")

    def pause(self, seconds):
        end = time.monotonic() + seconds
        self.wait(lambda: time.monotonic() >= end)

    def js(self, code):
        answers = []
        self.view.page().runJavaScript(code, 0, answers.append)
        self.wait(lambda: len(answers))
        return answers[0]

    @contextmanager
    def open(self):
        from PySide6.QtCore import Qt, QUrl, QEvent
        from PySide6.QtWebEngineWidgets import QWebEngineView
        from PySide6.QtWebEngineCore import (
            QWebEngineUrlRequestInterceptor,
            QWebEngineProfile,
            QWebEnginePage,
        )

        port = self.room.call("runtime.start")["port"]
        key = self.room.stage.key.encode()

        class StageOnly(QWebEngineUrlRequestInterceptor):
            def interceptRequest(self, info):
                url = info.requestUrl()
                if url.scheme() == "http" and url.host() == "127.0.0.1" and url.port() == port:
                    info.setHttpHeader(b"X-Vivian-Stage", key)
                elif url.scheme() not in ("about", "blob", "data"):
                    info.block(True)

        profile = QWebEngineProfile(self.app)
        interceptor = StageOnly(profile)
        profile.setUrlRequestInterceptor(interceptor)
        view = self.view = QWebEngineView()
        view.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        view.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
        view.resize(440, 540)
        page = QWebEnginePage(profile, view)
        page.setAudioMuted(True)
        view.setPage(page)
        try:
            view.show()
            view.load(QUrl(f"http://127.0.0.1:{port}/pet.html"))
            self.wait(lambda: self.room.stage.live().get("pet", {}).get("frames", 0), 90)
            client = self.room.stage.live()["pet"]
            assert client["source"] == "core" and client["model"] == "fish"
            channel = json.dumps(f"live-{client['model']}-{client['generation']}")
            self.js(
                "window.qaChannel=new BroadcastChannel(" + channel + ");"
                "window.qaFrames=[];qaChannel.onmessage=({data})=>{if(!data.image)return;"
                "qaFrames.push([Date.now()/1000,data.params.ParamMouthOpenY]);data.image.close()};"
                "setInterval(()=>qaChannel.postMessage({track:true}),500);"
                "qaChannel.postMessage({track:true});true"
            )
            self.wait(lambda: self.js("qaFrames.length") > 5)
            yield client
        finally:
            view.close()
            view.deleteLater()
            self.app.sendPostedEvents(None, QEvent.Type.DeferredDelete)
            profile.deleteLater()
            self.app.sendPostedEvents(None, QEvent.Type.DeferredDelete)

    def drain(self):
        return json.loads(self.js("JSON.stringify(qaFrames.splice(0))"))


def exercise(host, model, port, screen, out, log):
    def call(op, **args):
        reply = host.interaction.request(dict(version=1, op=op, args=args))
        assert reply.get("ok"), reply
        return reply

    call("runtime.start")
    s = host.interaction.live
    engine = s.speech
    player = engine.player
    assert player.sink is audio.Silent and not s.listener.open
    note = s.wb.create_note({"title": "合成口令与舞台联测"})["note"]["meta"]["id"]
    first, levels, duration = seed(STUDIO, s.wb.workspace, engine, s.studio)
    assert first == CACHED
    call("settings.set", read_aloud=True, cooldown=0)
    wait = screen.wait
    wait(lambda: not engine.warming.is_alive(), 240)
    assert s.models.recognizer
    log("prepared", recognition=s.models.recognizer, reference="fixture-01", cached=first)
    expected = [
        json.loads(x) for x in (INPUTS / "asr.jsonl").read_text(encoding="utf8").splitlines()
    ]
    accepted = []
    transcripts = []
    on_text = s.listener.on_text
    transcribe = s.models.transcribe

    def hear(phrase, mode):
        on_text(phrase, mode)
        accepted.append((phrase, s.last_decision["action"]))

    def traced_asr(path, *args, **kw):
        result = transcribe(path, *args, **kw)
        transcripts.append(result)
        return result

    s.listener.on_text = hear
    s.models.transcribe = traced_asr

    def start(mode):
        call("listen.start", mode=mode, note=note, confirm=True)
        if mode == "ptt":
            call("listen.hold", held=True)
        wait(lambda: s.listener.open and port.queue is not None)

    def speak(index, action):
        mode = s.listener.mode
        before = len(accepted)
        prior = len(transcripts)
        rate, raw = audio.read_wav(INPUTS / f"input-{index:02d}.wav")
        data = audio.resample(raw, rate, 16000)
        chunks = np.pad(data, (3200, 12800 + (-len(data)) % 320)).reshape(-1, 320)
        began = time.monotonic()
        paused = None
        for j, chunk in enumerate(chunks):
            if s.listener.mode == "off":
                break
            wait(lambda: time.monotonic() >= began + j * 0.02)
            wait(lambda: s.listener.mode == "off" or port.write(chunk))
            if paused is None and s.barged is not None:
                paused = round((time.monotonic() - began - 0.2) * 1000, 1)
        if mode == "ptt":
            call("listen.hold", held=False)
        wait(lambda: len(transcripts) > prior)
        if action == "ignore":
            screen.pause(0.22)
            assert len(accepted) == before
            actual = "ignore"
        else:
            wait(lambda: len(accepted) > before)
            actual = accepted[-1][1]
        log(
            "heard",
            source=index,
            prompt=expected[index]["prompt"],
            heard=transcripts[prior],
            mode=mode,
            expected=action,
            decision=actual,
            barge_after_file_start_ms=paused,
            requests_so_far=len(model.requests),
        )
        assert action == actual
        return paused

    def send(answer, count):
        prompt = s.draft
        assert prompt and len(model.requests) == count - 1
        before = time.time()
        turn = call("dialog.send", text=prompt, note=note, confirm=True)["turn"]
        wait(
            lambda: s.wb.turns.snapshot(turn)["status"] in ("completed", "failed", "cancelled"), 90
        )
        state = s.wb.turns.snapshot(turn)
        assert state["status"] == "completed" and state["text"] == answer, state["status"]
        assert len(model.requests) == count and not s.draft
        wait(lambda: turn in {r["id"] for r in call("memory.query", query=prompt)["hits"]})
        log(
            "confirmed",
            number=count,
            text=prompt,
            answer=state["text"],
            memory=state["memory"]["status"],
        )
        return before

    start("wake")
    speak(4, "ignore")
    assert not s.draft and not model.requests
    call("listen.mute")
    start("ptt")
    speak(10, "brief")
    assert s.draft and not call("memory.query", query=s.draft)["hits"]
    trace = Trace()
    player.sink = trace.sink(False)
    screen.drain()
    before = send(CACHED, 1)
    wait(lambda: trace.clock_start and player.sync and player.sync["ok"])
    assert engine.route == "library"
    seq = player.sync["seq"]
    wait(lambda: engine.job.done())
    screen.pause(0.25)
    frames = screen.drain()
    stats = correlate(trace.clocks, frames, levels, duration, 500)
    assert stats["correlation"] >= 0.75 and abs(stats["lag_ms"]) <= 100
    (out / "cached-frames.json").write_text(
        json.dumps(dict(frames=frames, clocks=trace.clocks, source=levels, duration=duration)),
        encoding="utf8",
    )
    log(
        "cached",
        seq=seq,
        after_confirmation_ms=round(1000 * (trace.clock_start - before), 1),
        **stats,
    )

    start("duplex")
    speak(11, "deep")
    assert len(model.requests) == 1 and s.draft
    trace = Trace()
    player.sink = trace.sink(False)
    screen.drain()
    before = send(GENERATED, 2)
    wait(lambda: trace.clock_start and player.sync and player.sync["seq"] > seq, 180)
    assert engine.route == "local"
    spoken = player.sync["seq"]
    assert player.sync["ok"]
    wait(lambda: player.position > 0.31)
    elapsed = round(trace.clock_start - before, 3)
    assert speak(13, "pause") is not None
    assert s.timeline.current.paused.is_set() and player.active
    stopped = player.position
    screen.pause(0.35)
    frozen = screen.drain()
    assert stopped == player.position and len(frozen) > 10
    assert max(v for _, v in frozen[-4:]) <= 0.03 and max(v for _, v in frozen) > 0.08
    log(
        "local_pause",
        seq=spoken,
        confirmed_to_first_progress_s=elapsed,
        position_s=round(stopped, 3),
        peak=round(max(v for _, v in frozen), 3),
        closed=max(v for _, v in frozen[-4:]),
    )
    start("wake")
    speak(2, "resume")
    wait(lambda: player.sync and player.sync["ok"] and player.sync["seq"] > spoken)
    resumed = player.sync["seq"]
    wait(lambda: engine.job.done())
    screen.pause(0.25)
    later = screen.drain()
    assert len(later) >= 10 and max(v for _, v in later) > 0.1
    assert not player.active and not host.companion.call("state.get")["active"]
    candidate = next(
        r for r in call("library.page", query=GENERATED)["rows"] if r["quality"]["status"] == "pass"
    )
    assert not candidate["approved"]
    log(
        "resume",
        seq=resumed,
        peak=round(max(v for _, v in later), 3),
        quality=candidate["quality"]["status"],
        approved=False,
    )
    (out / "pause-resume.json").write_text(
        json.dumps(dict(before=frozen, after=later, clocks=trace.clocks)), encoding="utf8"
    )

    start("ptt")
    old = engine.job
    count = len(engine.library.rows)
    speak(8, "silent")
    assert s.draft and len(model.requests) == 2 and not player.active
    screen.drain()
    send(QUIET, 3)
    screen.pause(1.0)
    silent = screen.drain()
    assert len(silent) >= 10 and max(v for _, v in silent) <= 0.03
    assert not player.active and old is engine.job and len(engine.library.rows) == count
    assert s.quiet_context and not engine.forecasts
    log("meeting", text_only=True, frames=len(silent), peak=max(v for _, v in silent))

    start("duplex")
    call("speech.say", text=first)
    wait(lambda: player.active and player.position > 0.2)
    emergency_start = time.time()
    assert speak(12, "cancel") is not None
    wait(lambda: not player.active and port.queue is None)
    assert trace.closed >= emergency_start
    released = round((trace.closed - emergency_start) * 1000 - 200, 1)
    screen.pause(0.4)
    status = call("state.get")
    assert not status["desktop"]["grants"] and not status["output"]["speaker"]
    assert status["input"]["mode"] == "off" and not status["input"]["open"]
    assert not s.timeline.current and len(model.requests) == 3 and not model.failures
    assert not engine.cloud and not s.draft
    assert not call("memory.query", query="紧急停止")["hits"]
    log(
        "done",
        turns=3,
        physical_mic=False,
        speaker=False,
        cloud=False,
        grants=0,
        release_after_file_start_ms=released,
        input_frames=port.frames,
    )


CACHED = "现在可以继续刚才的测试了。"
GENERATED = "你好，今天我们一起检查声音。"
QUIET = "收到，保留文字。"


def main():
    out = Path(tempfile.mkdtemp(dir=AREA, prefix="conversation-"))
    print(out.name, flush=True)
    start = time.perf_counter()

    def log(event, **data):
        row = dict(event=event, seconds=round(time.perf_counter() - start, 3), **data)
        with (out / "events.jsonl").open("a", encoding="utf8") as f:
            print(json.dumps(row, ensure_ascii=False), file=f)
        print(row, flush=True)

    with (
        _ModelServer([_Completion(text) for text in (CACHED, GENERATED, QUIET)]) as model,
        MonkeyPatch.context() as env,
    ):
        configure(env, out, model)
        for var in (
            "VIVIAN_TARGET_PROJECT",
            "VIVIAN_VOICE_URL",
            "VIVIAN_VOICE_KEY",
            "VIVIAN_VOICE_ID",
            "M9_JS_AFTER_LOAD",
            "DEEPSEEK_API_KEY",
        ):
            env.delenv(var, raising=False)
        env.setenv("FUSION_WORKSPACE", str(out / "workspace"))
        env.setenv(
            "QTWEBENGINE_CHROMIUM_FLAGS",
            "--no-proxy-server --disable-backgrounding-occluded-windows --disable-features=CalculateNativeWinOcclusion --disable-renderer-backgrounding --disable-background-timer-throttling",
        )
        from PySide6.QtWidgets import QApplication

        app = QApplication([sys.argv[0]])
        app.setQuitOnLastWindowClosed(False)
        port = Buffers()
        port.install(env)
        service = LocalService(out / "workspace", host_url="http://127.0.0.1:1")
        service.dispatcher = None
        install(service.workbench)
        host = _desktop_handler(service, "fixture")
        screen = StageDisplay(app, host.companion)
        try:
            with screen.open() as client:
                log(
                    "start",
                    provider="localhost",
                    model=client["model"],
                    source=client["source"],
                    capture="synthetic WAV buffers",
                    output="Silent",
                )
                exercise(host, model, port, screen, out, log)
        finally:
            host.interaction.close()
            host.companion.close()
            close_workbench(service.workbench)


if __name__ == "__main__":
    main()
