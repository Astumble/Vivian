import json
import shutil
from qa.gsv_training.fixtures import load_clips
from native_app.interaction.flow import Timeline
from native_app.interaction.library import scope
from native_app.interaction.models import LocalModels
from native_app.interaction.speech import Speech
from native_app.interaction.studio import Studio


def test_foreign_prompt_never_selects_output_language(tmp_path, monkeypatch):
    sample = load_clips()[0]
    inbox = tmp_path / "work" / "VoiceInbox"
    inbox.mkdir(parents=True)
    shutil.copyfile(sample["path"], inbox / "s.wav")
    studio = Studio(inbox.parent, tmp_path / "data")
    (clip,) = studio.ingest("s.wav", rights=True)
    studio.label(clip["id"], "試験", "ja", "自然", True)
    studio.reference(clip["id"])
    clock = Timeline()
    models = LocalModels(studio.root)
    calls = []

    def synth(text, ref, path, weights, **opts):
        calls.append((ref["lang"], opts["lang"]))
        shutil.copyfile(sample["path"], path)

    monkeypatch.setattr(models, "synthesize", synth)
    monkeypatch.setattr(
        models, "transcribe", lambda p, lang, stop: calls.append(lang) or sample["text"]
    )
    engine = Speech(studio, models, clock, lambda *a, **k: {"ok": True}, lambda *args: None)
    try:
        engine.say(clock.begin("turn", "test", "fish"), sample["text"])
        engine.job.result(timeout=12)
        assert calls[:2] == [("ja", "zh"), "zh"]
        assert "zh" in json.loads(scope(studio.snapshot(), "自然"))
    finally:
        engine.close()


def test_temporary_reference_is_preview_only_until_approved(tmp_path):
    import pytest

    store = Studio(tmp_path / "workspace", tmp_path / "vault")
    if not store.root.exists():
        store.root.mkdir()
    with pytest.raises(ValueError):
        store.snapshot()
    trial = store.snapshot("baiteng-short", preview=True)
    assert trial["ref"]["lang"] == "ja" and trial["weights"] is None
    assert store.state()["active"] == "base"
    with pytest.raises(PermissionError):
        store.temporary("baiteng-short", False)
    store.temporary("baiteng-short", True)
    assert Studio(store.workspace, store.root).snapshot()["key"] == trial["key"]
    store.temporary("", True)
    with pytest.raises(ValueError):
        store.snapshot()


def test_long_leading_silence_trim_keeps_onset_and_short_pauses():
    import numpy as np
    from native_app.interaction.audio import trim_lead

    word = np.full(5000, 0.2, dtype=np.float32)
    x = np.concatenate([np.zeros(16000), word, np.zeros(2100), word])
    result = trim_lead(16000, x)
    assert 1600 <= len(result) - 12100 <= 3200
    assert np.array_equal(result[-12100:], x[-12100:])
    assert np.array_equal(trim_lead(16000, x[-12600:]), x[-12600:])
