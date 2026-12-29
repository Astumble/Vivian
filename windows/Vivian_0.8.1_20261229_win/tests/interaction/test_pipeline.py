from qa.gsv_training.fixtures import load_clips
import shutil
from native_app.interaction.speech import Speech
from native_app.interaction.flow import Timeline
from native_app.interaction.studio import Studio
from native_app.interaction.models import LocalModels
from native_app.interaction.library import scope
import time


def test_verified_cache_to_silent_sink(tmp_path):
    sample = load_clips()[0]
    inbox = tmp_path / "work" / "VoiceInbox"
    inbox.mkdir(parents=True)
    shutil.copyfile(sample["path"], inbox / "demo.wav")
    studio = Studio(inbox.parent, tmp_path / "vault")
    (clip,) = studio.ingest("demo.wav", rights=True)
    studio.label(clip["id"], sample["text"], "zh", "自然", True)
    studio.reference(clip["id"])
    clock = Timeline()
    events = []
    engine = Speech(
        studio,
        LocalModels(studio.root),
        clock,
        lambda op, **kw: events.append(op) or {"ok": True},
        lambda *args: None,
    )
    try:
        key = scope(studio.snapshot(), "自然")
        ref = studio.clip_path(clip["id"])
        row = engine.library.screen(key, sample["text"], "自然", ref, sample["text"], ref)
        engine.library.approve(row["id"], True)
        t = clock.begin("turn", "a", "fish")
        before = time.perf_counter()
        engine.say(t, sample["text"])
        while not events and time.perf_counter() - before < 1:
            time.sleep(0.002)
        assert "speech.sync" in events and time.perf_counter() - before < 0.2
        assert engine.route == "library"
        engine.cancel()
        assert t.stop.is_set()
    finally:
        engine.close()
