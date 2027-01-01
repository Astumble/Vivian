"""Explicit, revocable WinMM capture. No startup listening. No durable recording."""

from collections import deque
import queue
from tempfile import TemporaryDirectory
from threading import Event, Thread
from pathlib import Path
import time
import re
import numpy as np

from .audio import DeviceError, write_wav
from .quality import canonical
from . import affect, affect_model
from .capture import CaptureProgress, input_failure


class Gate:
    def __init__(self, mode, wake="薇薇安"):
        self.mode, self.wake = mode, wake
        self.until = 0

    def accept(self, text, spoken=""):
        if self.mode == "off" or not text.strip():
            return None
        if self.mode in ("wake","live"):
            aliases = r"Vivian(?![a-z])|[薇微维]{2}安"
            name = aliases if self.wake == "薇薇安" else re.escape(self.wake)

            def echo_key(value):
                return re.sub(
                    name,
                    self.wake if self.wake == "薇薇安" else "唤醒词",
                    canonical(value),
                    flags=re.I,
                )

            if spoken and echo_key(text) in echo_key(spoken):
                return None
        if self.mode == "wake":
            m = re.match(r"^\s*(?:" + name + r")[\s,，。！!]*", text, re.I)
            if m:
                text = text[m.end() :]
                self.until = time.monotonic() + 7 if not text else 0
            elif time.monotonic() > self.until:
                return None
            else:
                self.until = 0
        s, t = canonical(spoken), canonical(text)
        if not t or s and (t in s or len(s) > 3 and s in t):
            return None
        return text.strip()


def cancel_echo(x, ref):
    if not ref:
        return x
    samples, pos = ref
    end = round(pos * 16000)
    window = samples[max(0, end - 6400) : end + 640]
    if len(window) < len(x):
        return x
    corr = np.correlate(window, x)
    # A loud unrelated vowel used to outscore the actual, softer return.
    # Compare *normalized* correlations using sliding window energy.
    prefix = np.empty(len(window) + 1, dtype=np.float64)
    prefix[0] = 0.0
    np.cumsum(window * window, dtype=np.float64, out=prefix[1:])
    energy = prefix[len(x) :] - prefix[: -len(x)]
    idx = int(np.argmax(corr * corr / np.maximum(energy, 0.0001)))
    echo = window[idx : idx + len(x)]
    power = float(energy[idx])
    if power > 0.0001 and abs(corr[idx]) > 0.57 * np.sqrt((x @ x) * power):
        return x - echo * float(corr[idx]) / power
    return x


class Utterance:
    @classmethod
    def for_input(cls, pause_ms):
        try:
            from native_app.gsv_training.voicing import Detector

            return cls(pause_ms, Detector())
        except Exception:
            # A missing dependency must not open a network connection or
            # prevent manual input. The level-based endpoint remains available.
            return cls(pause_ms)

    def __init__(self, pause_ms, detector=None):
        self.pause = max(10, pause_ms // 20)
        self.noise = 0.0025
        self.detector = detector
        self.prosody = None
        self.reset()

    def reset(self):
        if self.detector is not None:
            self.detector.reset()
        self.lead = deque(maxlen=15 if self.detector is not None else 10)
        self.chunks = []
        self.speaking = False
        self.silence = self.voiced = 0

    def flush(self):
        audio = np.concatenate(self.chunks) if self.voiced >= 7 and self.chunks else None
        self.reset()
        return audio

    def feed(self, x, reference=None):
        x = cancel_echo(x.astype(np.float32), reference)
        energy = np.sqrt(np.mean(x**2))
        live = energy > max(0.009, self.noise * 2.7)
        if self.detector is not None:
            try:
                score = self.detector.feed(x)
                live = energy > 0.002 and score >= (0.35 if self.speaking else 0.5)
            except Exception:
                self.detector = None
                if self.prosody:
                    self.prosody.publish(None)
                    self.prosody = None
            else:
                if self.prosody:
                    self.prosody.feed(x, float(energy), score if live else 0.)
        if not self.speaking:
            self.lead.append(x)
            if not live:
                self.noise = 0.95 * self.noise + 0.05 * min(0.035, energy)
                self.voiced = 0
                return
            self.voiced += 1
            if self.voiced < 3:
                return
            self.speaking = True
            self.chunks = list(self.lead)
            return
        self.chunks.append(x)
        self.voiced += int(live)
        self.silence = 0 if live else self.silence + 1
        if self.silence >= self.pause or len(self.chunks) >= 1000:
            return self.flush()


class Listener:
    def __init__(self, models, player, on_text, on_barge, on_error):
        self.models, self.player = models, player
        self.on_text, self.on_barge, self.on_error = on_text, on_barge, on_error
        self.mode = "off"
        self.stop = Event()
        self.hold = False
        self.open = False
        self.spoken = ""
        self.spoken_at = 0
        self.on_empty = lambda: None
        self.threads = []
        self.stats = {}
        self.on_fault = lambda: None
        self.index = -1
        self.started = 0
        self.on_end = lambda: None
        self.on_first = lambda stop: None
        self.voice = None
        self.context = lambda: None
        self.progress = None

    def meter(self) -> dict:
        meter = dict(self.stats, mode=self.mode, open=self.open, device=self.index)
        started = meter.pop("recognizing", None)
        if started is not None and not self.stop.is_set() and not meter.get("error"):
            elapsed = time.monotonic() - started
            if elapsed >= 1.5:
                meter.update(asr_wait=round(elapsed, 1),
                             message=f"本机识别处理中 · 已等 {elapsed:.1f} 秒，首次加载较慢，可停止")
        if "opening" in meter and not self.stop.is_set() and not meter.get("error"):
            elapsed = time.monotonic() - meter["opening"]
            if elapsed >= 2:
                meter.update(opening_slow=True, message=f"麦克风启动超时，仍在等待系统响应（{elapsed:.1f} 秒），可停止")
        return meter

    def mute(self) -> None:
        self.stats = {}
        self.stop.set()
        if self.voice:
            self.voice.close()
            self.voice = None
        self.mode, self.hold = "off", False
        self.open = False
        self.on_empty()
        for t in self.threads:
            if t.is_alive() and t is not __import__("threading").current_thread():
                t.join(0.25)
        # A delayed capture thread reports its own terminal state after cleanup.
        if self.progress and (not self.threads or not self.threads[0].is_alive()):
            self.progress.finish()
        self.progress = None
        self.threads = []

    def start(self, mode: str, wake: str, pause_ms: int, *, index: int = -1) -> None:
        from .capture import inputs

        if (
            mode not in ("off", "ptt", "wake", "duplex", "dictate", "live")
            or not 1 <= len(wake) <= 20
            or not canonical(wake)
            or type(index) is not int
        ):
            raise ValueError("请选择有效输入模式、设备和唤醒词")
        self.mute()
        if mode == "off":
            return
        try:
            available = inputs()
        except OSError as exc:
            CaptureProgress(1 if mode in ("dictate", "ptt") else 2).finish(1)
            raise ValueError("无法列出输入设备，请检查麦克风连接") from exc
        if index not in {d["id"] for d in available}:
            CaptureProgress(1 if mode in ("dictate", "ptt") else 2).finish(1)
            raise ValueError("原输入设备不可用，请在「设备与选项」重新选择")
        self.mode, self.index = mode, index
        self.hold = mode == "dictate"
        self.started = time.monotonic()
        self.stop = stop = Event()
        pending = queue.Queue(maxsize=3)
        gate = Gate(mode, wake)
        self.voice = affect.Source(2)
        self.threads = [
            Thread(target=self._capture, args=(stop, mode, pause_ms, pending, self.voice), daemon=True),
            Thread(target=self._recognize, args=(stop, gate, pending, self.on_text), daemon=True),
        ]
        for thread in self.threads:
            thread.start()

    def _capture(self, stop, mode, pause_ms, pending, voice):
        from contextlib import closing
        from .capture import lease, packets

        def push(data):
            if data is None or stop.is_set():
                return
            recent = self.player.active or time.monotonic() - self.spoken_at < 1.2
            if pending.full():
                self.on_error("识别忙，本段未提交，请稍后再说", None)
                self.on_empty()
                return
            pending.put_nowait(
                (data, self.spoken if recent else "", stats, progress,
                 self.context() if mode == "live" else None)
            )

        def enabled():
            return mode not in ("ptt", "dictate") or self.hold

        def trace(stage):
            nonlocal last
            stats["events"].setdefault(stage, round((time.monotonic() - start) * 1000))
            if stage == "Start":
                # Device open time is not the time waiting for a first sample.
                last = time.monotonic()
                stats.pop("opening", None)
            if stage == "Start" and self.stop is stop and not stop.is_set():
                self.open = True

        stats = self.stats
        progress = None
        warmed = False
        try:
            while not stop.is_set():
                if mode == "ptt" and not enabled():
                    stop.wait(0.012)
                    continue
                start = time.monotonic() if mode == "ptt" else self.started
                stats = dict(
                    origin=start, events={}, samples=0, level=0, peak=0, error="", message="准备录音"
                )
                if self.stop is not stop:
                    return
                self.stats = stats
                manual = mode in ("dictate", "ptt")
                progress = self.progress = CaptureProgress(1 if manual else 2)
                frames, voiced = [], False
                with lease("microphone"):
                    vad = Utterance.for_input(pause_ms)
                    stats["vad"] = "Silero" if vad.detector else "energy"
                    window = None
                    if stop.is_set():
                        return
                    if enabled():
                        stats["opening"] = last = time.monotonic()
                        with closing(packets(self.index, stop, enabled, trace)) as stream:
                            for x in stream:
                                if stop.is_set() or self.stop is not stop:
                                    return
                                if x is None or not len(x):
                                    if time.monotonic() - last > 1.5:
                                        raise TimeoutError(
                                            "stream" if stats["samples"] else "first_frame"
                                        )
                                    continue
                                last = time.monotonic()
                                if not stats["samples"]:
                                    trace("First")
                                progress.frame()
                                peak = round(float(abs(x).max()), 4)
                                stats.update(
                                    samples=stats["samples"] + len(x),
                                    level=peak,
                                    peak=max(peak, stats["peak"]),
                                    message="录音中",
                                )
                                if not warmed:
                                    self.on_first(stop)
                                    warmed = True
                                if self.player.active:
                                    self.spoken_at = last
                                before = vad.speaking
                                if vad.detector is not None and window != voice.window:
                                    window = voice.window
                                    vad.prosody = affect_model.Prosody(voice.put)
                                data = vad.feed(x, self.player.reference)
                                if not before and vad.speaking:
                                    trace("Voice")
                                    voiced = True
                                    if self.player.active and mode in ("duplex", "live"):
                                        self.on_barge()
                                if manual:
                                    frames.append(x)
                                    if stats["samples"] >= 16000 * 55:
                                        self.hold = False
                                else:
                                    push(data)
                                    if before and not vad.speaking and data is None:
                                        self.on_empty()
                if stop.is_set() or stop is not self.stop:
                    return
                voice.put(None)
                self.open = False
                stats["level"] = 0
                if not manual:
                    # Continuous input must never reopen after an unexpected EOF.
                    raise TimeoutError("stream" if stats["samples"] else "first_frame")
                if voiced and frames:
                    stats["message"] = "识别中"
                    push(np.concatenate(frames))
                else:
                    stats.update(
                        error="silence" if frames else "no_samples", reason=8 if frames else 6,
                        message="未检测到人声，请靠近麦克风" if frames else "未收到采样，请重试",
                    )
                    progress.finish(8 if frames else 6)
                    if mode == "dictate":
                        stop.set()
                        self.mode = "off"
                        self.on_fault()
                        return
                    self.on_empty()
                if mode == "dictate":
                    self.on_end()
                    return
        except Exception as exc:
            if stop.is_set() and isinstance(exc, DeviceError) and exc.stage in (
                "Reset", "UnprepareHeader", "Close"
            ):
                if progress:
                    progress.finish(12)
                if self.stop is stop:
                    self.stats = dict(error=exc.stage, reason=12, code=exc.code, message=str(exc))
                    self.on_error(str(exc), exc)
            elif not stop.is_set() and self.stop is stop:
                stop.set()
                self.mode, self.open, self.hold = "off", False, False
                stage = getattr(exc, "stage", type(exc).__name__)
                if isinstance(exc, TimeoutError):
                    stage = str(exc)
                reason, message = input_failure(exc, self.index == -2, bool(stats.get("samples")))
                if "opening" in stats:
                    message += f" · 启动耗时 {time.monotonic()-stats.pop('opening'):.2f} 秒"
                if progress:
                    progress.finish(reason)
                stats.update(
                    error=stage, reason=reason, level=0,
                    code=getattr(exc, "code", getattr(exc, "hresult", getattr(exc, "winerror", None))),
                    message=message,
                )
                self.on_fault()
                self.on_error(message, exc)
        finally:
            voice.close()
            if progress and stop.is_set():
                progress.finish()
            if stop is self.stop:
                self.open = False
                if stop.is_set():
                    self.on_empty()

    def _recognize(self, stop, gate, pending, deliver):
        while not stop.is_set():
            try:
                data, spoken, stats, progress, signal = pending.get(timeout=0.1)
            except queue.Empty:
                continue
            try:
                trace_start = stats["recognizing"] = time.monotonic()
                self.models.root.mkdir(parents=True, exist_ok=True)
                with TemporaryDirectory(dir=self.models.root) as area:
                    path = Path(area) / "capture.wav"
                    write_wav(path, 16000, data)
                    text = self.models.transcribe(path, stop=stop.is_set)
                stats.pop("recognizing", None)
                stats["asr_ms"] = round((time.monotonic() - trace_start) * 1000)
                phrase = gate.accept(text, spoken)
                stats["events"]["Recognized"] = round((time.monotonic() - stats["origin"]) * 1000)
                if stop.is_set() or stop is not self.stop:
                    return
                if phrase:
                    stats.update(message="识别完成", error="", reason=0)
                    if gate.mode == "live":
                        deliver(phrase, gate.mode, signal)
                    else:
                        deliver(phrase, gate.mode)
                    if gate.mode in ("dictate", "ptt"):
                        progress.finish()
                    if gate.mode == "dictate":
                        return
                else:
                    self.on_empty()
                    if gate.mode in ("dictate", "ptt"):
                        stats.update(message="未识别到有效内容，请重试", error="empty", reason=9)
                        progress.finish(9)
                        if gate.mode == "dictate":
                            stop.set()
                            self.mode = "off"
                            self.on_fault()
                            return
                    # Wake-word or echo rejection does not mean a live stream failed.
            except Exception as exc:
                if stop.is_set() or stop is not self.stop:
                    return
                stop.set()
                self.mode, self.hold = "off", False
                self.on_empty()
                stats.pop("recognizing", None)
                stats.update(message="识别失败，请检查本地识别模型或重试", error="asr", reason=10)
                progress.finish(10)
                self.on_fault()
                self.on_error(stats["message"], exc)
                return
