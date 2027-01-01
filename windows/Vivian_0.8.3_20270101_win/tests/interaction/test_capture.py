"""B13 · simulate WinMM errors without requesting any device."""

import ctypes
from types import SimpleNamespace
from threading import Event

from native_app.interaction.listening import Listener


def test_f9_retry_reports_failed_device_phase(monkeypatch):
    errors = []
    done = Event()
    monkeypatch.setattr(ctypes.windll.winmm, "waveInOpen", lambda *_: 4)
    listener = Listener(
        None,
        SimpleNamespace(active=None),
        None,
        None,
        lambda msg, exc: (errors.append(msg), done.set()) if exc else None,
    )
    try:
        for _ in (5.2, 13.5):
            done.clear()
            listener.start("ptt", "薇薇安", 400)
            listener.hold = True
            assert done.wait(4)
            listener.mute()
        print(errors)
        assert len(errors) == 2 and all("Open" in x and "4" in x for x in errors)
    finally:
        listener.mute()


def test_stalled_device_times_out_without_reopening(monkeypatch):
    done = Event()
    monkeypatch.setattr(ctypes.windll.winmm, "waveInOpen", lambda *_: 0)
    for name in ("PrepareHeader", "AddBuffer", "Start", "Reset", "UnprepareHeader", "Close"):
        monkeypatch.setattr(ctypes.windll.winmm, "waveIn" + name, lambda *_: 0)
    listener = Listener(
        None, SimpleNamespace(active=None), None, None, lambda msg, exc: done.set() if exc else None
    )
    try:
        listener.start("ptt", "薇薇安", 400)
        listener.hold = True
        assert done.wait(3)
        assert listener.meter()["error"] == "first_frame"
        assert listener.mode == "off" and not listener.open
    finally:
        listener.mute()


def test_competing_window_cannot_steal_device_or_block_reopen():
    import time
    from uuid import uuid4
    from concurrent.futures import ThreadPoolExecutor
    from native_app.interaction.capture import lease
    import pytest

    def try_open(kind):
        with lease(kind):
            return True

    with ThreadPoolExecutor(max_workers=1) as other:
        for device in ("camera", "microphone"):
            kind = "qa-" + device + uuid4().hex
            for _ in range(3):
                with lease(kind):
                    with pytest.raises(PermissionError, match="另一个 Vivian"):
                        other.submit(try_open, kind).result(2)
                start = time.monotonic()
                assert other.submit(try_open, kind).result(2)
                assert time.monotonic() - start < 2


def test_convert_device_mix_to_mono_preserves_boundaries():
    from native_app.interaction.wasapi import MixInput
    import numpy as np
    import pytest

    for rate in (16000, 44100, 48000, 96000):
        t = np.arange(rate) / rate
        for dtype, tag, bits, gain in [
            ("<f4", 3, 32, 1),
            ("<i2", 1, 16, 32768),
            ("<i4", 1, 32, 2147483648),
        ]:
            signal = (np.sin(t * 2 * np.pi * 500) * 0.5 * gain).astype(dtype)
            stream = np.column_stack((signal, np.zeros_like(signal))).tobytes()
            decoder = MixInput(rate, 2, tag, bits)
            step = 2 * bits // 8 * 227
            chunks = [decoder.feed(stream[pos : pos + step]) for pos in range(0, len(stream), step)]
            pcm = np.concatenate(chunks)
            assert len(pcm) == 16000 and abs(pcm.max() - 0.25) < 0.01
            assert np.max(np.abs(np.diff(pcm))) < 0.07
            assert np.allclose(pcm, MixInput(rate, 2, tag, bits).feed(stream), atol=0.00001)
    high = np.sin(np.arange(48000) * 2 * np.pi * 12000 / 48000).astype("<f4")
    assert abs(MixInput(48000, 1, 3, 32).feed(high.tobytes())[128:]).max() < 0.015
    with pytest.raises(ValueError):
        MixInput(48000, 2, 17, 32)
