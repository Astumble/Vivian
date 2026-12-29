"""Offline duplex audio without opening a recording device."""

from pathlib import Path
import numpy as np
import pytest
from native_app.interaction.audio import read_wav, resample
from native_app.interaction.listening import Utterance


@pytest.mark.parametrize("hz", [0, 50, 225, 520, 1000])
def test_stationary_noise_cannot_barge_in(hz):
    front = Utterance.for_input(540)
    assert front.detector is not None
    rng = np.random.default_rng(7)
    x = rng.normal(0, 0.012, 32000) + 0.05 * np.sin(2 * np.pi * hz * np.arange(32000) / 16000)
    for block in x.reshape(-1, 320):
        assert front.feed(block) is None
        assert not front.speaking


def test_voice_over_noise_and_reset():
    root = Path(__file__).resolve().parents[2] / "reports/gsv_training"
    r, recording = read_wav(root / "samples/fixture-01.wav")
    signal = resample(recording, r, 16000)
    rng = np.random.default_rng(5)
    front = Utterance.for_input(540)
    y = np.pad(signal, (16000, 24000 + (-len(signal)) % 320))
    mixture = (y + rng.normal(0, 0.013, len(y))).astype("f")
    pieces = []
    for i, block in enumerate(mixture.reshape(-1, 320)):
        result = front.feed(block)
        if i < 50:
            assert not front.speaking
        if result is not None:
            pieces.append(result)
    assert pieces and not front.speaking
    assert sum(len(x) for x in pieces) > 0.72 * len(signal)
    front.reset()
    assert not front.speaking and not front.chunks and not front.lead


def test_detector_falls_back_if_local_file_disappears(monkeypatch, tmp_path):
    from native_app.gsv_training import voicing

    monkeypatch.setattr(voicing, "MODEL", tmp_path / "no-model.onnx")
    front = Utterance.for_input(540)
    assert front.detector is None
    for _ in range(6):
        front.feed(np.ones(320, dtype="f") * 0.12)
    assert front.speaking
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize(("delay", "gain"), [(1280, 0.38), (1071, 0.22), (2400, 0.41)])
def test_echo_of_uneven_speech_never_looks_like_a_second_voice(delay, gain):
    root = Path(__file__).resolve().parents[2] / "reports/gsv_training"
    rate, x = read_wav(root / "samples/fixture-01.wav")
    ref = resample(x, rate, 16000)
    ref = np.pad(ref, (0, (-len(ref)) % 320 + 16000))
    signal = np.pad(ref, (delay, 0))[: len(ref)] * gain
    signal += np.random.default_rng(4).normal(0, 0.002, len(ref))
    front = Utterance.for_input(540)
    for i, block in enumerate(signal.reshape(-1, 320)):
        assert front.feed(block, (ref, (i + 1) * 0.020)) is None
        assert not front.speaking
