"""16-bit PCM. One dedicated Windows device handle per segment, no global sound control."""

import ctypes as c
from contextlib import contextmanager
from threading import Lock
from time import perf_counter, time
from uuid import uuid4
import wave

import numpy as np


def read_wav(path, limit=60):
    with wave.open(str(path), "rb") as f:
        rate, n, channels = f.getframerate(), f.getnframes(), f.getnchannels()
        if (
            f.getsampwidth() != 2
            or channels not in (1, 2)
            or not 8000 <= rate <= 96000
            or not 1 <= n <= rate * limit
        ):
            raise ValueError("请选用时长合适的 16 位 PCM WAV")
        x = np.frombuffer(f.readframes(n), dtype="<i2")
        if len(x) != n * channels:
            raise ValueError("音频文件不完整")
        return rate, x.reshape(-1, channels).mean(1).astype(np.float32) / 32768


def write_wav(path, rate, x):
    with wave.open(str(path), "wb") as f:
        f.setparams((1, 2, rate, 0, "NONE", ""))
        f.writeframes(pcm(x))


def pcm(x):
    return (np.clip(x, -1, 0.99996) * 32768).round().astype("<i2").tobytes()


def trim_lead(rate: int, samples: np.ndarray) -> np.ndarray:
    """Keep 150 ms before first non-silent sample. Do not edit tails or internal gaps."""
    active = np.flatnonzero(abs(samples) > .002)
    if active.size and active[0] > rate*.45:
        return samples[active[0]-round(rate*.15):]
    return samples


def resample(x, rate, target):
    if target == rate:
        return x
    return np.interp(
        np.arange(round(len(x) * target / rate)) * rate / target, np.arange(len(x)), x
    ).astype(np.float32)


def envelope(x, seconds):
    n = min(1200, max(2, round(seconds * 40)))
    y = np.pad(x, (0, (-len(x)) % n)).reshape(n, -1)
    rms = np.sqrt((y * y).mean(1))
    return np.clip(rms / max(0.03, np.quantile(rms, 0.95)), 0, 1).round(4).tolist()


class Format(c.Structure):
    _pack_ = 1
    _fields_ = [
        ("tag", c.c_ushort),
        ("channels", c.c_ushort),
        ("rate", c.c_uint),
        ("speed", c.c_uint),
        ("align", c.c_ushort),
        ("bits", c.c_ushort),
        ("extra", c.c_ushort),
    ]


class Header(c.Structure):
    _fields_ = [
        ("data", c.c_void_p),
        ("size", c.c_uint),
        ("used", c.c_uint),
        ("user", c.c_size_t),
        ("flags", c.c_uint),
        ("loops", c.c_uint),
        ("next", c.c_void_p),
        ("reserved", c.c_size_t),
    ]


class DeviceError(OSError):
    def __init__(self, stage: str, code: int):
        reason = {2: "设备不存在，请重选", 4: "设备被占用，请释放后重试",
                  32: "设备不支持此格式，请重选", 7: "设备未就绪，请检查连接"}.get(
                      code, "请检查系统麦克风权限、连接和设备设置")
        self.stage, self.code = stage, code
        super().__init__(code, f"WinMM {stage} ({code}) · {reason}")


def checked(code: int, stage: str = "Audio") -> None:
    if code:
        raise DeviceError(stage, code)


@contextmanager
def device(rate, buffers, record=False, *, index=-1, trace=None):
    handle = c.c_void_p()
    fmt = Format(1, 1, rate, rate * 2, 2, 16, 0)

    def call(name, *args):
        fn = getattr(c.windll.winmm, ("waveIn" if record else "waveOut") + name)
        checked(fn(handle, *args), name)
        if trace:
            trace(name)

    fn = c.windll.winmm.waveInOpen if record else c.windll.winmm.waveOutOpen
    checked(fn(c.byref(handle), index, c.byref(fmt), 0, 0, 0), "Open")
    if trace:
        trace("Open")
    headers = []
    failed = False
    try:
        for buf in buffers:
            row = Header(c.addressof(buf), c.sizeof(buf))
            call("PrepareHeader", c.byref(row), c.sizeof(row))
            headers.append(row)
            call("AddBuffer" if record else "Write", c.byref(row), c.sizeof(row))
        if record:
            call("Start")
        yield call, headers
    except Exception:
        failed = True
        raise
    finally:
        # Keep the first driver error, but still try every release operation.
        first_error = None
        def release(name, *args):
            nonlocal first_error
            try:
                call(name, *args)
            except OSError as exc:
                if first_error is None:
                    first_error = exc

        release("Reset")
        for row in headers:
            release("UnprepareHeader", c.byref(row), c.sizeof(row))
        release("Close")
        if first_error is not None and not failed:
            raise first_error


class Speaker:
    @classmethod
    def prime(cls):
        """Open only on explicit opt-in; wake an idle endpoint with digital zero."""
        from time import sleep

        with cls(32000, np.zeros(1280, dtype=np.float32)) as output:
            deadline = perf_counter() + 1
            while output.elapsed() <= 0:
                if perf_counter() > deadline:
                    raise OSError("本机输出设备未响应")
                sleep(0.008)
            return output.backend

    def __init__(self, rate, x):
        self.data = pcm(x)
        self.rate = rate
        self.backend = "closed"

    def __enter__(self):
        from .wasapi import SharedOutput

        self.stream = SharedOutput(self.rate, self.data)
        try:
            self.stream.__enter__()
            self.backend = "wasapi"
        except OSError:
            # Legacy devices may not support shared format conversion. Fall back
            # only before playback starts so a line can never be spoken twice.
            self.stream = device(self.rate, [c.create_string_buffer(self.data, len(self.data))])
            self.call, self.rows = self.stream.__enter__()
            self.backend = "waveOut"
        return self

    def elapsed(self):
        if self.backend == "wasapi":
            return self.stream.elapsed()
        if self.rows[0].flags & 1:
            return float("inf")
        pos = (c.c_uint * 3)(2, 0, 0)
        self.call("GetPosition", c.byref(pos), c.sizeof(pos))
        return pos[1] / {1: 1000, 2: self.rate, 4: self.rate * 2}[pos[0]]

    def pause(self, value):
        if self.backend == "wasapi":
            return self.stream.pause(value)
        self.call("Pause" if value else "Restart")

    def __exit__(self, *args):
        self.stream.__exit__(*args)


class Silent:
    """Clocked PCM sink for offline rehearsal. Never opens a sound device."""

    def __init__(self, rate, x):
        self.frames = len(x)

    def __enter__(self):
        self.start = perf_counter()
        return self

    def elapsed(self):
        return perf_counter() - self.start

    def pause(self, value):
        if value:
            self.at = perf_counter()
        else:
            self.start += perf_counter() - self.at

    def __exit__(self, *args):
        pass


class Player:
    def __init__(self, timeline, stage, sink=Silent):
        self.timeline, self.stage, self.sink = timeline, stage, sink
        self.lock = Lock()
        self.active = self.reference = None
        self.sync = None
        self.position = 0
        self.segment = ""
        self.motion_generation = None
        self.motion = ""

    def turn_for(self, ticket):
        # Stopping a Live2D motion permanently retires its id. After resume,
        # keep every further phrase on the replacement id of this same reply.
        return self.motion if self.motion_generation == ticket.generation else ticket.turn

    def stop(self, ticket=None):
        ticket = ticket or self.timeline.current
        if ticket and self.timeline.cancel(ticket):
            if self.active is ticket:
                self.stage("motion.stop", turn=self.motion)
            return True
        return False

    def play(self, ticket, path, started=None):
        if not self.timeline.valid(ticket):
            return False
        rate, x = read_wav(path)
        with self.lock:
            for i in range(0, len(x), 45 * rate):
                if not self._segment(
                    ticket, rate, x[i : i + 45 * rate], started if not i else None
                ):
                    return False
            return True

    def _segment(self, ticket, rate, x, started):
        while ticket.paused.is_set() and not ticket.stop.wait(0.02):
            pass
        if not self.timeline.valid(ticket):
            return False
        self.segment = uuid4().hex
        duration = len(x) / rate
        levels = envelope(x, duration)
        self.motion = self.turn_for(ticket)
        self.motion_generation = ticket.generation
        self.position = 0
        self.reference = (resample(x, rate, 16000), 0.0)
        self.active = ticket
        try:
            if ticket.stop.is_set():
                return False
            with self.sink(rate, x) as output:
                sync = True
                deadline = perf_counter() + duration + 5
                while not ticket.stop.is_set():
                    if ticket.paused.is_set():
                        before = perf_counter()
                        output.pause(True)
                        self.stage("motion.stop", turn=self.motion)
                        while ticket.paused.is_set() and not ticket.stop.wait(0.02):
                            pass
                        if ticket.stop.is_set():
                            return False
                        self.motion = uuid4().hex
                        deadline += perf_counter() - before
                        output.pause(False)
                        sync = True
                    pos = output.elapsed()
                    self.position = min(duration, pos)
                    if pos >= duration:
                        return True
                    if perf_counter() > deadline:
                        raise TimeoutError("音频设备超时")
                    self.reference = (self.reference[0], pos)
                    if sync and (pos > 0 or isinstance(output, Silent)):
                        sync = False
                        offset = min(len(levels) - 2, int(pos * len(levels) / duration))
                        # The sink already advanced. Pin sample zero of the remaining
                        # envelope to its actual playback time, before dispatch can stall.
                        skip = duration * offset / len(levels)
                        origin = time() - pos + skip
                        response = self.stage(
                            "speech.sync",
                            turn=self.motion,
                            duration=max(0.2, duration - skip),
                            played_at_ms=round(origin * 1000),
                            envelope=levels[offset:],
                        )
                        self.sync = dict(
                            ok=response.get("ok", False) and not response.get("suppressed"),
                            seq=response.get("seq"),
                            offset=pos,
                            played_at_ms=round(origin * 1000),
                        )
                        if started:
                            started()
                            started = None
                    ticket.stop.wait(0.008)
                return False
        finally:
            if ticket.stop.is_set():
                self.stage("motion.stop", turn=self.motion)
            self.active = self.reference = None
