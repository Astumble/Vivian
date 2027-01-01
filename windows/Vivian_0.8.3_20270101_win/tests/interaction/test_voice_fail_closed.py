"""B15 fault matrix. Only temporary WAV and model fixtures are used."""

import json
from pathlib import Path
import shutil
from types import SimpleNamespace

import pytest

from native_app.interaction import models
from native_app.interaction.flow import Timeline
from native_app.interaction.library import scope
from native_app.interaction.speech import Speech
from native_app.interaction.studio import Studio, fingerprint
from qa.gsv_training.fixtures import load_clips


@pytest.mark.parametrize("fault", ["reference", "weights", "language", "old_scope", "twice"])
def test_unusable_voice_cannot_play_or_send(tmp_path, monkeypatch, fault):
    inbox = tmp_path / "workspace" / "VoiceInbox"
    inbox.mkdir(parents=True)
    source = Path(load_clips()[0]["path"])
    shutil.copyfile(source, inbox / "fixture.wav")
    studio = Studio(inbox.parent, tmp_path / "data")
    (clip,) = studio.ingest("fixture.wav", rights=True)
    studio.label(clip["id"], "試験", "ja", "自然", True)
    studio.reference(clip["id"])
    timeline = Timeline()
    model = models.LocalModels(studio.root)
    notes, local, cloud, audio = [], [], [], []
    engine = Speech(
        studio,
        model,
        timeline,
        lambda *a, **k: {"ok": True},
        lambda *a: notes.append(" ".join(map(str, a))),
    )
    engine.filler = False
    text = "这是测试内容。"
    key = scope(studio.snapshot(), "自然")
    engine.cloud = SimpleNamespace(key=key, synthesize=lambda *args: cloud.append(args))
    monkeypatch.setattr(engine, "_play", lambda *args: audio.append(args))

    def synthesize(text, ref, path, weights, **kwargs):
        local.append((ref["lang"], kwargs["lang"], kwargs["seed"]))
        shutil.copyfile(source, path)

    monkeypatch.setattr(model, "synthesize", synthesize)
    monkeypatch.setattr(model, "transcribe", lambda *args: "转录不符")
    monkeypatch.setattr(
        engine.library, "check", lambda *args, **kw: dict(status="fail", issues=["缺字"])
    )
    try:
        if fault == "reference":
            monkeypatch.setattr(models, "GSV", tmp_path / "no-reference")
            studio.current["temporary"] = "baiteng-short"
        if fault == "weights":
            path = studio.root / "changed.ckpt"
            path.write_bytes(b"before")
            studio.current["versions"]["base"].update(
                weights={"gpt": path.name}, digest={"gpt": fingerprint(path)}
            )
            path.write_bytes(b"after")
        if fault == "old_scope":
            old = json.loads(key)
            old.pop(-2)
            old_key = json.dumps(old, ensure_ascii=False, separators=(",", ":"))
            cached = studio.root / "previous.wav"
            shutil.copyfile(source, cached)
            engine.library.rows["old"] = dict(
                id="old",
                text=text,
                style="自然",
                approved=True,
                scope=old_key,
                file=cached.name,
                digest=fingerprint(cached),
                source="local",
                quality=dict(
                    status="pass",
                    limits=engine.library.limits,
                    content=1,
                    speaker=dict(status="pass"),
                    noise_check=dict(status="pass"),
                ),
            )
            assert engine.library.match(old_key, text, "自然") == cached
            assert engine.library.match(key, text, "自然") is None
        ticket = timeline.begin("test", "fault", "fish")
        if fault == "language":
            with pytest.raises(ValueError, match="中文"):
                engine.say(ticket, "おはようございます。")
            assert not engine.job
        else:
            engine.say(ticket, text)
            engine.job.result(timeout=6)
            assert engine.route == "text" and "文字回退" in notes[-1]
            if fault == "weights":
                assert "权重发生变化" in notes[-1]
            if fault == "reference":
                assert "参考缺失" in notes[-1]
        if fault in ("old_scope", "twice"):
            assert local == [("ja", "zh", 31), ("ja", "zh", 32)]
            assert sum("未通过质检" in n for n in notes) == 2
        else:
            assert not local
        assert not cloud and not audio and not engine.player.active
    finally:
        engine.close()
        model.close()
        studio.close()
