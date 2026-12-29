from qa.gsv_training.fixtures import load_clips
from native_app.interaction.audio import read_wav, write_wav
from native_app.interaction.quality import inspect_voice


def test_pitch_shifts_fail_second_gate(tmp_path):
    sample = load_clips()[0]
    rate, x = read_wav(sample["path"])
    for multiplier in (0.72, 1.4, 1.65, 1.83):
        path = tmp_path / "pitch.wav"
        write_wav(path, round(rate * multiplier), x)
        result = inspect_voice(path, sample["text"], sample["text"], sample["path"])
        assert result["status"] != "pass" and result["speaker"]["status"] != "pass"


def test_short_noise_burst_cannot_pass(tmp_path):
    import numpy as np

    sample = load_clips()[0]
    rate, x = read_wav(sample["path"])
    x[rate : rate + rate // 10] = np.random.default_rng(31).normal(0, 0.19, rate // 10)
    path = tmp_path / "burst.wav"
    write_wav(path, rate, x)
    q = inspect_voice(path, sample["text"], sample["text"], sample["path"])
    assert q["status"] != "pass" and q["noise_check"]["status"] != "pass"
