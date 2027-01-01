"""Opt-in exercise of Windows rendering with digital zero. Never reads an input device."""

import os
import time

import numpy as np
import pytest


def test_invalid_output_format_fails_before_open():
    from native_app.interaction.wasapi import SharedOutput

    for rate, payload in ((16000, b""), (32000, b"odd"), (0, bytes(500)), (200000, bytes(2))):
        with pytest.raises(ValueError):
            SharedOutput(rate, payload)


def test_output_stop_and_pause():
    if os.getenv("VIVIAN_GSV_ZERO_OUTPUT") != "1":
        pytest.skip("Set VIVIAN_GSV_ZERO_OUTPUT=1 for a silent output driver probe")
    from native_app.interaction.audio import Speaker

    assert Speaker.prime() == "wasapi"
    for rate in (32000, 16000, 44100, 48000):
        x = np.zeros(int(rate * 0.34), dtype=np.float32)
        started = time.perf_counter()
        with Speaker(rate, x) as sink:
            assert sink.backend == "wasapi"
            deadline = time.perf_counter() + 1.0
            values = []
            while time.perf_counter() < deadline:
                pos = sink.elapsed()
                values.append(pos)
                if pos >= 0.07:
                    break
                time.sleep(0.006)
            assert 0.07 <= values[-1] < 0.20
            sink.pause(True)
            frozen = sink.elapsed()
            time.sleep(0.07)
            assert abs(frozen - sink.elapsed()) < 0.02
            sink.pause(False)
            while time.perf_counter() < deadline:
                values.append(sink.elapsed())
                if values[-1] >= len(x) / rate:
                    break
                time.sleep(0.008)
            assert np.all(np.diff(values) >= 0)
            assert values[-1] >= len(x) / rate
            assert time.perf_counter() - started >= 0.36


def test_opening_speaker_requires_explicit_user_confirmation(monkeypatch):
    from types import SimpleNamespace
    from native_app.interaction.audio import Speaker, Silent
    from native_app.interaction.commands import dispatch

    opened = []
    machine = SimpleNamespace(sink=Silent)
    speech = SimpleNamespace(player=machine, cancel=lambda: None)
    session = SimpleNamespace(speech=speech, desk=None, studio=None, listener=None)
    monkeypatch.setattr(Speaker, "prime", lambda: opened.append(True))
    with pytest.raises(PermissionError):
        dispatch(session, "output.set", dict(enabled=True))
    assert not opened and machine.sink is Silent
    dispatch(session, "output.set", dict(enabled=True, confirm=True))
    assert opened == [True] and machine.sink is Speaker
    dispatch(session, "output.set", dict(enabled=False))
    assert opened == [True] and machine.sink is Silent
