"""The model can be preloaded without a microphone or an arbitrary input path."""

import pytest

from native_app.interaction.models import LocalModels


def test_asr_preload_is_explicit_and_cancellable(tmp_path):
    client = LocalModels(tmp_path)
    try:
        assert client.asr.proc is None and client.tts.proc is None
        with pytest.raises(InterruptedError):
            client.prepare_asr(stop=lambda: True)
        with pytest.raises(InterruptedError):
            client.prepare_tts(stop=lambda: True)
        assert client.asr.proc is None and not list(tmp_path.iterdir())
        with pytest.raises(ValueError):
            client.prepare_asr(lang="other")
    finally:
        client.close()


def test_malformed_audio_cannot_launch_recognition(tmp_path):
    path = tmp_path / "broken.wav"
    path.write_bytes(b"\x00" * 34)
    client = LocalModels(tmp_path)
    try:
        with pytest.raises(ValueError):
            client.transcribe(path)
        assert client.asr.proc is None
    finally:
        client.close()
