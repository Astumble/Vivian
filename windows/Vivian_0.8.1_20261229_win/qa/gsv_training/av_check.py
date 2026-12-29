"""Real Vivian cache -> player -> Room v1 -> Cubism renderer -> mirrored mouth frames.

No microphone. The optional WASAPI or waveOut clock receives equal-length *zeros*.
This is a software/render latency check, never an acoustic end-to-end measurement.
"""

import argparse
import ctypes
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import sys
import tempfile
import time
from uuid import uuid4

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from verify import AREA, ROOT, fixtures
from native_app.interaction import audio
from native_app.interaction.flow import Timeline
from native_app.interaction.library import scope
from native_app.interaction.speech import Speech
from native_app.interaction.studio import Studio
from native_app.live2d.room import Room


class NoSynthesis:
    def close(self):
        pass

    def synthesize(self, *args, **kwargs):
        raise AssertionError("缓存验证禁止调用合成器")


class Trace:
    def __init__(self):
        self.clocks = []
        self.opened = self.closed = self.clock_start = None

    def sink(self, driver):
        source = audio.Speaker if driver else audio.Silent
        parent = self

        class Monitor(source):
            def __init__(self, rate, x):
                super().__init__(rate, np.zeros_like(x))

            def __enter__(self):
                result = super().__enter__()
                parent.opened = time.time()
                parent.backend = getattr(self, "backend", "silent")
                return result

            def elapsed(self):
                seconds = super().elapsed()
                now = time.time()
                if np.isfinite(seconds):
                    parent.clocks.append([now, seconds])
                    if seconds > 0 and parent.clock_start is None:
                        parent.clock_start = now
                return seconds

            def __exit__(self, *args):
                try:
                    return super().__exit__(*args)
                finally:
                    parent.closed = time.time()

        return Monitor


def correlate(clocks, frames, levels, duration, radius_ms=250):
    a, b = np.asarray(clocks), np.asarray(frames)
    if len(a) < 25 or len(b) < 15:
        raise ValueError("采样帧数不足")
    use = b[(b[:, 0] > a[0, 0] + 0.1) & (b[:, 0] < a[-1, 0] - 0.07)]
    if len(use) < 12 or np.ptp(use[:, 1]) < 0.1:
        raise ValueError("没有有效口型")
    position = np.interp(use[:, 0], a[:, 0], a[:, 1])
    grid = np.linspace(0, duration, len(levels) + 1)
    target = np.r_[levels, 0.0]
    scored = []
    for lag in range(-radius_ms, radius_ms + 1):
        match = np.interp(position - lag / 1000.0, grid, target)
        if np.std(match) < 1e-5:
            continue
        scored.append((float(np.corrcoef(match, use[:, 1])[0, 1]), lag))
    correlation, lag = max(scored)
    return dict(
        lag_ms=lag,
        correlation=round(correlation, 4),
        frames=len(use),
        mouth_range=[round(float(np.min(use[:, 1])), 3), round(float(np.max(use[:, 1])), 3)],
    )


def seed(source, work, speech, studio):
    rows = [
        json.loads(line)
        for line in (source / "events.jsonl").read_text(encoding="utf8").splitlines()
    ]
    item = next(row for row in rows if row["event"] == "preview" and row["version"] == "trained")
    ref = Path(fixtures()[0]["path"])
    inbox = work / "VoiceInbox"
    inbox.mkdir(exist_ok=True)
    shutil.copyfile(ref, inbox / ref.name)
    (clip,) = studio.ingest(ref.name, rights=True)
    studio.label(clip["id"], fixtures()[0]["text"], "zh", "自然", True)
    studio.reference(clip["id"])
    settings = studio.snapshot()
    path = studio.root / "candidate.wav"
    shutil.copyfile(source / "player/trained.wav", path)
    expected = item["expected"]
    key = scope(settings, "自然")
    record = speech.library.screen(
        key, expected, "自然", path, item["result"]["transcript"], settings["ref"]["path"]
    )
    assert record["quality"]["status"] == "pass", record["quality"]
    assert speech.library.match(key, expected, "自然") is None
    speech.library.approve(record["id"], True)
    assert speech.library.match(key, expected, "自然") == path
    assert not speech.library.match(key, "不" + expected, "自然")
    assert not speech.library.match(key, expected, "开心")
    assert not speech.library.match(
        scope(dict(settings, version="different"), "自然"), expected, "自然"
    )
    rate, x = audio.read_wav(path)
    length = len(x) / rate
    return expected, audio.envelope(x, length), length


def resources():
    import win32api
    import win32process

    info = win32process.GetProcessMemoryInfo(win32api.GetCurrentProcess())
    handles = ctypes.c_ulong()
    ctypes.windll.kernel32.GetProcessHandleCount(ctypes.c_void_p(-1), ctypes.byref(handles))
    return dict(
        private_mb=round(info["PagefileUsage"] / 1048576, 2),
        working_mb=round(info["WorkingSetSize"] / 1048576, 2),
        handles=handles.value,
    )


def run(source, driver, cycles, seconds=0, delay_ms=0):
    out = Path(tempfile.mkdtemp(prefix="av-", dir=AREA))
    workspace = out / "workspace"
    workspace.mkdir()
    os.environ.update(
        VIVIAN_HOME=str(out / "home"),
        FUSION_WORKSPACE=str(workspace),
        QTWEBENGINE_CHROMIUM_FLAGS=(
            "--no-proxy-server --disable-backgrounding-occluded-windows "
            "--disable-features=CalculateNativeWinOcclusion "
            "--disable-renderer-backgrounding --disable-background-timer-throttling"
        ),
    )
    from PySide6.QtCore import Qt, QUrl, QEvent
    from PySide6.QtWidgets import QApplication
    from PySide6.QtWebEngineWidgets import QWebEngineView
    from PySide6.QtWebEngineCore import (
        QWebEngineUrlRequestInterceptor,
        QWebEngineProfile,
        QWebEnginePage,
    )

    app = QApplication([sys.argv[0]])
    app.setQuitOnLastWindowClosed(False)
    room = Room(workspace)
    studio = Studio(workspace, out / "studio")
    clock = Timeline()
    messages = []
    radius = 500
    packets = []

    def stage(op, **args):
        if op != "speech.sync":
            return room.call(op, **args)
        received = time.time()
        if delay_ms:
            time.sleep(delay_ms / 1000)
        reply = room.call(op, **args)
        assert reply["ok"] and not reply.get("suppressed")
        packets.append(
            dict(
                received=received,
                returned=time.time(),
                played_at_ms=args["played_at_ms"],
                origin=reply["started"] + reply.get("voiceStart", 0),
            )
        )
        return reply

    speech = Speech(
        studio,
        NoSynthesis(),
        clock,
        stage,
        lambda msg, e=None: messages.append([msg, str(e or "")]),
    )
    channel = None
    w = None
    profile = None

    def event(name, **data):
        row = dict(event=name, at=time.time(), **data)
        with (out / "events.jsonl").open("a", encoding="utf8") as f:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
        if name != "cycle" or not seconds or data["index"] % 25 == 0:
            print(json.dumps(row, ensure_ascii=False), flush=True)

    def until(check, timeout=8):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            app.processEvents()
            result = check()
            if result:
                return result
            if messages:
                raise RuntimeError(str(messages[-2:]))
            time.sleep(0.003 if timeout <= 10 else 0.015)
        raise TimeoutError(str(room.call("state.get").get("clients", {}))[:320])

    def delay(seconds):
        limit = time.monotonic() + seconds
        until(lambda: time.monotonic() >= limit, seconds + 1)

    def js(script):
        result = []
        page.runJavaScript(script, 0, result.append)
        until(lambda: len(result))
        return result[0]

    try:
        event(
            "start",
            folder=out.name,
            output="driver-zero" if driver else "silent-clock",
            seconds=seconds,
            pid=os.getpid(),
            delay_ms=delay_ms,
            correlation_window_ms=radius,
        )
        code = ROOT / "app/native_app"
        targets = [
            code / "interaction" / (module + ".py")
            for module in (
                "library",
                "audio",
                "speech",
                "flow",
                "predict",
                "load",
                "quality",
                "wasapi",
                "batch",
                "studio",
            )
        ]
        targets += [
            code / "live2d/player.js",
            code / "live2d/stage.py",
            code / "live2d/room.py",
            code / "live2d/contract.py",
            code / "live2d/policy.py",
        ]
        (out / "versions.json").write_text(
            json.dumps(
                {
                    str(f.relative_to(ROOT)): hashlib.sha256(f.read_bytes()).hexdigest()
                    for f in targets + [Path(__file__)]
                },
                indent=2,
            ),
            encoding="utf8",
        )
        line, levels, duration = seed(source, workspace, speech, studio)
        port = room.call("runtime.start")["port"]

        class OnlyLocal(QWebEngineUrlRequestInterceptor):
            def interceptRequest(self, info):
                url = info.requestUrl()
                if url.scheme() == "http" and url.host() == "127.0.0.1" and url.port() == port:
                    info.setHttpHeader(b"X-Vivian-Stage", room.stage.key.encode())
                elif url.scheme() not in ("data", "blob", "about"):
                    info.block(True)

        profile = QWebEngineProfile(app)
        channel = OnlyLocal(profile)
        profile.setUrlRequestInterceptor(channel)
        w = QWebEngineView()
        w.resize(440, 540)
        w.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        w.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
        page = QWebEnginePage(profile, w)
        page.setAudioMuted(True)
        w.setPage(page)
        w.show()
        w.load(QUrl(f"http://127.0.0.1:{port}/pet.html"))

        def ready():
            client = room.stage.live().get("pet", {})
            if client.get("error"):
                raise RuntimeError("渲染器：" + str(js("document.querySelector('output').value")))
            return client if client.get("frames", 0) > 0 else None

        client = until(ready, 90)
        event("ready", model=client["model"], source=client["source"], size=client["size"])
        assert client["source"] == "core"
        # Subscribe through the shipped panel's public image/parameter mirror.
        name = json.dumps("live-" + client["model"] + "-" + str(client["generation"]))
        js(
            """window.framesQA=[];
              window.channelQA=new BroadcastChannel("""
            + name
            + """);
              channelQA.onmessage=({data})=>{
                if (!data.image) return;
                framesQA.push([Date.now()/1000,data.params.ParamMouthOpenY]);
                data.image.close();
              };
              window.trackQA=setInterval(()=>channelQA.postMessage({track:true}),500);
              channelQA.postMessage({track:true}); true"""
        )
        until(lambda: js("framesQA.length") > 5, 10)
        if driver:
            begin = time.perf_counter()
            device = audio.Speaker.prime()
            event(
                "enable",
                backend=device,
                device_startup_ms=round((time.perf_counter() - begin) * 1000, 2),
            )
        i = 0
        started = time.monotonic()
        last_frame = 0
        while time.monotonic() - started < seconds if seconds else i < cycles:
            cycle_begin = time.monotonic()
            client = room.stage.live().get("pet", {})
            assert not client.get("error") and client.get("frames", 0) > last_frame
            last_frame = client["frames"]
            ticket = clock.begin(uuid4().hex, "demo", "fish")
            monitor = Trace()
            speech.player.sink = monitor.sink(driver)
            js("framesQA.length=0")
            begin = time.time()
            speech.say(ticket, line)
            until(lambda: monitor.clock_start is not None)
            assert speech.route == "library", speech.route
            cancel = None
            if i % 2:
                delay(0.68)
                cancel = time.time()
                speech.cancel(ticket)
            until(speech.job.done)
            assert not messages, messages
            delay(0.38 if cancel else 0.15)
            frames = json.loads(js("JSON.stringify(framesQA)"))
            assert len(packets) == i + 1, packets[-1:]
            packet = packets[-1]
            assert abs(packet["played_at_ms"] - packet["origin"] * 1000) < 1.1
            data = dict(
                index=i,
                sync=packet,
                started=begin,
                opened=monitor.opened,
                first=monitor.clock_start,
                closed=monitor.closed,
                cancel=cancel,
                driver=driver,
                clocks=monitor.clocks,
                frames=frames,
                source=levels,
                duration=duration,
            )
            (out / f"frames-{i:02}.json").write_text(json.dumps(data), encoding="utf8")
            stats = (
                correlate(monitor.clocks, frames, levels, duration, radius)
                if cancel is None
                else {}
            )
            first = round(1000 * (monitor.clock_start - begin), 2)
            end = round(1000 * (monitor.closed - cancel), 2) if cancel else None
            if cancel:
                assert not room.call("state.get")["active"]
                assert not clock.valid(ticket)
                # A stopped stream may still have frames in the render queue.
                # Count the first sustained closed pose after the last nonzero one.
                tail = [(t, value) for t, value in frames if t >= cancel]
                last_open = max((j for j, (_, v) in enumerate(tail) if v > 0.03), default=-1)
                closed = tail[last_open + 1 :]
                stats["closed_mouth_ms"] = (
                    round(1000 * (closed[0][0] - cancel), 2) if len(closed) >= 2 else None
                )
                stats["tail_frames"] = len(tail)
            event(
                "cycle",
                index=i,
                backend=monitor.backend,
                dispatch_ms=round(1000 * (packet["returned"] - packet["received"]), 2),
                first_position_ms=first,
                stop_ms=end,
                elapsed=round(time.monotonic() - started, 3),
                rendered=last_frame,
                fps=client.get("fps"),
                **resources(),
                **stats,
            )
            if not cancel:
                speech.cancel(ticket)
            i += 1
            if seconds:
                # Keep the real renderer and its regular heartbeat alive between utterances.
                remaining = min(started + seconds, cycle_begin + 20) - time.monotonic()
                if remaining > 0:
                    delay(remaining)
            else:
                delay(0.2)
        event("done", cycles=i, elapsed=round(time.monotonic() - started, 3), **resources())
    finally:
        speech.close()
        studio.close()
        if w is not None:
            w.close()
            w.deleteLater()
            app.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        if profile is not None:
            profile.deleteLater()
            app.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        room.close()
    return out


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--studio", required=True)
    parser.add_argument("--driver", action="store_true")
    parser.add_argument(
        "--delay-ms", type=int, default=0, help="Test an artificial 0–400 ms dispatch delay."
    )
    parser.add_argument("--cycles", type=int, default=4, choices=range(2, 31))
    parser.add_argument(
        "--seconds", type=int, default=0, help="Keep the renderer alive. Silent clock only."
    )
    opts = parser.parse_args()
    if not 0 <= opts.delay_ms <= 400:
        parser.error("测试延迟仅支持 0–400 毫秒")
    if not 0 <= opts.seconds <= 7200 or (opts.driver and opts.seconds):
        parser.error("长测仅限静音时钟，最长 2 小时")
    if not re.fullmatch(r"studio-[a-z0-9_]+", opts.studio):
        parser.error("只可选择合成测试档案")
    source = (AREA / opts.studio).resolve(strict=True)
    if source.parent != AREA.resolve():
        raise ValueError("不能使用外部路径")
    print(run(source, opts.driver, opts.cycles, opts.seconds, opts.delay_ms))
