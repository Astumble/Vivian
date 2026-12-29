"""Explicit, revocable WinMM capture. No startup listening. No durable recording."""

from collections import deque
import ctypes as c
import queue
from tempfile import TemporaryDirectory
from threading import Event, Thread
from pathlib import Path
import time
import re
import numpy as np

from .audio import device, write_wav
from .quality import canonical


class Gate:
    def __init__(self, mode, wake="薇薇安"):
        self.mode, self.wake = mode, wake
        self.until = 0

    def accept(self, text, spoken=""):
        if self.mode == "off" or not text.strip():
            return None
        if self.mode == "wake":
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

    def mute(self):
        self.mode = "off"
        self.stop.set()
        self.on_empty()
        self.hold = False
        for t in self.threads:
            if t is not __import__("threading").current_thread():
                t.join(0.35)
        self.threads = []

    def start(self, mode, wake, pause_ms):
        if (
            mode not in ("off", "ptt", "wake", "duplex")
            or not 1 <= len(wake) <= 20
            or not canonical(wake)
        ):
            raise ValueError("请选择有效输入模式和唤醒词")
        self.mute()
        if mode == "off":
            return
        self.mode = mode
        self.stop = stop = Event()
        pending = queue.Queue(maxsize=3)
        gate = Gate(mode, wake)
        self.threads = [
            Thread(target=self._capture, args=(stop, mode, pause_ms, pending), daemon=True),
            Thread(target=self._recognize, args=(stop, gate, pending), daemon=True),
        ]
        for t in self.threads:
            t.start()

    def _capture(self, stop, mode, pause_ms, pending):
        def push(data):
            if data is not None and not stop.is_set():
                if pending.full():
                    try:
                        pending.get_nowait()
                    except queue.Empty:
                        pass
                recent = self.player.active or time.monotonic() - self.spoken_at < 1.2
                pending.put_nowait((data, self.spoken if recent else ""))

        def enabled():
            return mode != "ptt" or self.hold or c.windll.user32.GetAsyncKeyState(0x78) & 0x8000

        try:
            vad = Utterance.for_input(pause_ms)
            if vad.detector is None and not stop.is_set():
                self.on_error("本机人声检测不可用，暂用音量和停顿判断", None)
            while not stop.is_set():
                if not enabled():
                    stop.wait(0.015)
                    continue
                vad.reset()
                buffers = [c.create_string_buffer(640) for _ in range(8)]
                with device(16000, buffers, True) as (call, headers):
                    self.open = True
                    i = 0
                    while not stop.is_set() and enabled():
                        head = headers[i]
                        if not head.flags & 1:
                            stop.wait(0.005)
                            continue
                        if head.used == 640:
                            x = (
                                np.frombuffer(buffers[i].raw, dtype="<i2").astype(np.float32)
                                / 32768
                            )
                            if self.player.active:
                                self.spoken_at = time.monotonic()
                            before = vad.speaking
                            data = vad.feed(x, self.player.reference)
                            push(data)
                            if before and not vad.speaking and data is None:
                                self.on_empty()
                            if (
                                not before
                                and vad.speaking
                                and self.player.active
                                and mode != "wake"
                            ):
                                self.on_barge()
                        head.used = 0
                        call("AddBuffer", c.byref(head), c.sizeof(head))
                        i = (i + 1) % len(headers)
                    if vad.speaking:
                        data = vad.flush()
                        if data is None:
                            self.on_empty()
                        push(data)
                self.open = False
        except Exception as exc:
            if not stop.is_set():
                self.on_error("录音设备异常，已关闭麦克风", exc)
                self.mode = "off"
                stop.set()
        finally:
            self.open = False
            if stop is self.stop:
                self.on_empty()

    def _recognize(self, stop, gate, pending):
        while not stop.is_set():
            try:
                data, spoken = pending.get(timeout=0.2)
            except queue.Empty:
                continue
            try:
                self.models.root.mkdir(parents=True, exist_ok=True)
                with TemporaryDirectory(dir=self.models.root) as area:
                    path = Path(area) / "capture.wav"
                    write_wav(path, 16000, data)
                    text = self.models.transcribe(path, stop=stop.is_set)
                phrase = gate.accept(text, spoken)
                if not stop.is_set() and phrase:
                    self.on_text(phrase, gate.mode)
                elif not stop.is_set():
                    self.on_empty()
            except InterruptedError:
                return
            except Exception as exc:
                if not stop.is_set():
                    self.on_empty()
                    self.on_error("识别失败，请检查本地识别模型或重试", exc)
