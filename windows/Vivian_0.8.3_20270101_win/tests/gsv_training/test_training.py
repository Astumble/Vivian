"""Tests at the trainer boundary, independent of the user's clips, keys and ports."""

from qa.gsv_training.fixtures import load_clips
from pathlib import Path
import wave

import pytest

from native_app.gsv_training import doctor, train


def test_worker_keeps_librosa_cache_in_job_when_shell_folders_unavailable(tmp_path, monkeypatch):
    import sys
    from types import SimpleNamespace
    from native_app.gsv_training import worker

    def lookup(name, *args, **kwargs):
        if name == "librosa":
            raise OSError("no Windows LocalAppData in this worker")
        return name, args, kwargs

    dirs = SimpleNamespace(user_cache_dir=lookup)
    monkeypatch.setitem(sys.modules, "appdirs", dirs)
    worker.isolate_audio_cache(tmp_path)
    assert Path(dirs.user_cache_dir("librosa")) == tmp_path / "cache" / "librosa"
    assert dirs.user_cache_dir("other", 1, version="2") == ("other", (1,), {"version": "2"})
    assert not list(tmp_path.iterdir())


def test_missing_runtime_is_reported_without_installing(tmp_path):
    location = tmp_path / "no-install"
    check = doctor(location)
    assert check["device"] == "cpu"
    assert check["ok"] is False
    assert any("python.exe" in issue for issue in check["issues"])
    assert not location.exists()


def test_early_cancel_leaves_no_training_files(tmp_path):
    with pytest.raises(InterruptedError):
        train(tmp_path / "job", [], cancelled=lambda: True)
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize(
    "field,bad",
    [("text", "   "), ("text", "换行\n伪造|记录"), ("lang", "??"), ("path", "missing.wav")],
)
def test_rejects_malformed_training_rows_before_start(tmp_path, field, bad):
    example = {"text": "测试音频。", "path": str(tmp_path / "voice.wav"), "lang": "zh"}
    with pytest.raises(ValueError):
        train(tmp_path / "job", [{**example, field: bad}, example])
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize("kind", ["truncated", "sample_rate", "silent", "metadata", "linebreak"])
def test_unusable_audio_and_labels_never_reach_torch(tmp_path, kind):
    wav = tmp_path / "test.wav"
    with wave.open(str(wav), "wb") as out:
        out.setparams((1, 2, 4000 if kind == "sample_rate" else 16000, 0, "NONE", ""))
        out.writeframes((b"\0\0\0\0" if kind == "silent" else b"\x00\x40\x00\x09") * 8000)
    if kind == "truncated":
        wav.write_bytes(wav.read_bytes()[:54])
    text = {"metadata": "\x0b", "linebreak": "\u2028"}.get(kind, "，")
    with pytest.raises(ValueError):
        train(
            tmp_path / "job",
            [dict(path=wav, text="你好" + text + "再见")],
            progress=lambda e: pytest.fail("Validation should happen before starting a job"),
        )
    assert not (tmp_path / "job").exists()


def test_existing_install_is_never_used_as_scratch(tmp_path, monkeypatch):
    wave_path = tmp_path / "wave.wav"
    with wave.open(str(wave_path), "wb") as out:
        out.setparams((1, 2, 16000, 0, "NONE", ""))
        out.writeframes(b"\0\x30\0\x10" * 16000)
    monkeypatch.setenv("VIVIAN_GSV_HOME", str(tmp_path))
    with pytest.raises(ValueError, match="工作区"):
        train(tmp_path / "run", [dict(path=wave_path, text="你好")])
    assert not (tmp_path / "run").exists()


def test_real_local_training_and_export(tmp_path):
    import os

    sample = Path(__file__).resolve().parents[2] / "reports/gsv_training/clips.json"
    if os.environ.get("VIVIAN_GSV_RUN") != "1":
        pytest.skip("Opt in to real offline GPT-SoVITS training with VIVIAN_GSV_RUN=1")
    assert doctor()["ok"], doctor()
    clips = load_clips(sample)
    log = []
    result = train(
        tmp_path / "checkout", clips[:2], gpt_epochs=1, sovits_epochs=1, progress=log.append
    )
    assert result["ok"] and result["device"] == "cpu"
    for key in ("gpt", "sovits"):
        weight = Path(result[key])
        assert weight.is_relative_to(tmp_path)
        assert weight.stat().st_size > 1_000_000
        assert any(step["stage"] == key and step["loss"] > 0 for step in log if "loss" in step)
    assert log[-1]["progress"] == 1
