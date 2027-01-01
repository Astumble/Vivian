"""Confirmed multi-sentence reuse plus repeated foreground cancellation on the real CPU."""

import argparse
import json
from pathlib import Path
import re
import shutil
import sys
import tempfile
import time
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parent))
from verify import AREA, fixtures
from native_app.interaction.audio import Silent, read_wav
from native_app.interaction.flow import Timeline
from native_app.interaction.library import scope
from native_app.interaction.models import LocalModels
from native_app.interaction.quality import canonical
from native_app.interaction.speech import Speech
from native_app.interaction.studio import Studio
from native_app.live2d.room import Room


def run(source, skip_models):
    area = Path(tempfile.mkdtemp(prefix="continuation-", dir=AREA))
    before = time.monotonic()

    def elapsed():
        return round(time.monotonic() - before, 4)

    def log(event, **data):
        entry = dict(event=event, elapsed=elapsed(), **data)
        with (area / "events.jsonl").open("a", encoding="utf8") as f:
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")
        print(json.dumps(entry, ensure_ascii=False), flush=True)

    log("start", area=area.name, quality=source.name, output="Silent")
    work = area / "workspace"
    inbox = work / "VoiceInbox"
    inbox.mkdir(parents=True)
    fixture = fixtures()[0]
    shutil.copyfile(fixture["path"], inbox / "test.wav")
    studio = Studio(work, area / "private")
    models = LocalModels(studio.root)
    clock = Timeline()
    room = Room(work)
    syncs = []
    errors = []

    def stage(op, **params):
        result = room.call(op, **params)
        if op == "speech.sync":
            assert result.get("ok") and not result.get("suppressed"), result
            syncs.append(dict(at=elapsed(), seq=result.get("seq"), duration=params["duration"]))
        return result

    def notify(msg, error=None):
        if error:
            errors.append(type(error).__name__)
        log("message", text=msg)

    speech = Speech(studio, models, clock, stage, notify)
    assert speech.player.sink is Silent
    try:
        room.call("runtime.start")
        (clip,) = studio.ingest("test.wav", rights=True, normalize=False, denoise=False)
        studio.label(clip["id"], fixture["text"], "zh", "自然", True)
        studio.reference(clip["id"])
        settings = studio.snapshot()
        ref = settings["ref"]
        key = scope(settings, "自然")
        # All actions are isolated in this new QA directory.
        proof = json.loads((source / "report.json").read_text(encoding="utf8"))
        for item in proof["cases"]:
            row = item["tests"][-1]
            path = source / row["file"]
            if (
                path.parent != source
                or path.resolve() != path
                or not re.fullmatch("line-[0-9]+-[0-9]+[.]wav", path.name)
            ):
                raise ValueError("请选择验证过的合成音频批次")
            dest = studio.root / path.name
            shutil.copyfile(path, dest)
            result = speech.library.screen(
                key, item["text"], "自然", dest, row["after"]["transcript"], ref["path"]
            )
            assert result["quality"]["status"] == "pass", (
                item["text"],
                result["quality"]["issues"],
            )
            speech.library.approve(result["id"], True)
        parts = ["你好。", "我在听。", "好的，我先检查一下。"]
        said = []
        speech.on_spoken = said.append
        t = clock.begin(uuid4().hex, "composed", "fish")
        start = elapsed()
        speech.say(t, parts[0] + parts[1] + "\n" + parts[2])
        speech.job.result(timeout=10)
        assert not errors and said == parts and not models.tts.proc and not models.asr.proc
        assert len(syncs) == 3 and len({event["seq"] for event in syncs}) == 3
        gaps = [
            round((b["at"] - a["at"] - a["duration"]) * 1000, 1) for a, b in zip(syncs, syncs[1:])
        ]
        log(
            "confirmed",
            first_sync_ms=round((syncs[0]["at"] - start) * 1000, 1),
            gaps_ms=gaps,
            order=said,
            syncs=syncs,
            models_started=False,
        )
        speech.cancel(t)
        if not skip_models:
            start = elapsed()
            models.prepare_tts(ref=ref)
            p = models.tts.proc
            log("prepared", seconds=round(elapsed() - start, 3))
            for i, delay in enumerate((1.4, 3.0, 0.4)):
                dest = studio.root / f"cancel-{i}.wav"
                start = time.monotonic()
                try:
                    models.synthesize(
                        "这是一段不需要播放的候选语音，用户已经换了一个新的问题。",
                        ref,
                        dest,
                        stop=lambda: time.monotonic() - start >= delay,
                    )
                except InterruptedError:
                    pass
                else:
                    raise AssertionError("过时的候选没有停止")
                same = models.tts.proc is p and p.poll() is None
                log(
                    "cancel",
                    i=i,
                    deadline=delay,
                    cleanup=models.tts.last_cancel,
                    stayed_warm=same,
                    no_file=not dest.exists(),
                )
                assert not dest.exists() and same
            start = elapsed()
            path = studio.root / "answer.wav"
            expected = "好的，我先检查一下。"
            models.synthesize(expected, ref, path)
            cost = elapsed() - start
            rate, pcm = read_wav(path)
            actual = models.transcribe(path)
            assert canonical(actual) == canonical(expected) and models.tts.proc is p
            q = speech.library.check(key, expected, "自然", path, actual, ref["path"])
            log(
                "next",
                same_model=True,
                text=actual,
                reference=expected,
                generation_s=round(cost, 3),
                clip_s=round(len(pcm) / rate, 3),
                quality=q["status"],
            )
            assert q["status"] == "pass"
        assert not errors and said == parts
        log(
            "done",
            errors=errors,
            no_microphone=True,
            no_speaker=True,
            real_synthesis=not skip_models,
        )
    finally:
        speech.close()
        studio.close()
        room.close()


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--quality", required=True)
    p.add_argument("--skip-models", action="store_true")
    args = p.parse_args()
    if not re.fullmatch("quality-[a-z0-9_]+", args.quality):
        p.error("请指定本机的合成语音验证编号")
    source = (AREA / args.quality).resolve(strict=True)
    if source.parent != AREA.resolve():
        p.error("禁止使用外部素材")
    run(source, args.skip_models)
