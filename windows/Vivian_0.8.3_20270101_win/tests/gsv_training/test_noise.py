"""Use the same offline phrase with and without localized audio defects."""

from pathlib import Path

import numpy as np
import pytest

from native_app.interaction.audio import read_wav

FIXTURES = Path(__file__).resolve().parents[2] / "reports/gsv_training/samples"


def test_short_defects_do_not_hide_in_quiet_regions():
    from native_app.gsv_training.noise import inspect_noise

    if not (FIXTURES / "fixture-01.wav").is_file():
        pytest.skip("Only system-generated test clips are used")
    for path in sorted(FIXTURES.glob("fixture-*.wav")):
        sr, x = read_wav(path)
        assert inspect_noise(x, sr)["status"] == "pass"
    n = len(x)
    rng = np.random.default_rng(4)
    noise = rng.normal(0.0, 0.05, n)
    t = np.arange(n) / sr
    for name, fault in {
        "burst": noise * ((t > 1) & (t < 1.1)) * 5,
        "hiss": noise * ((t > 1) & (t < 3)),
        "crackle": np.where(np.arange(n) % 2500 < 900, noise, 0.0),
        "hum": np.sin(t * 50 * 2 * np.pi) * 0.03 * ((t > 2) & (t < 4)),
        "beep": np.sin(t * 1000 * 2 * np.pi) * 0.06 * ((t > 2) & (t < 3)),
    }.items():
        result = inspect_noise(x + fault, sr)
        assert result["status"] != "pass", (name, result)
        assert result["reason"]


def test_steady_pitched_voice_changes_are_not_hum():
    from native_app.gsv_training.noise import inspect_noise

    for rate in (16000, 22050, 32000, 48000):
        t = np.arange(rate * 3) / rate
        phase = 2 * np.pi * (190 * t + 10 * t**2)
        x = 0.11 * np.sin(phase) + 0.08 * np.sin(2 * phase) + 0.03 * np.sin(3 * phase)
        assert inspect_noise(x, rate)["status"] == "pass"
