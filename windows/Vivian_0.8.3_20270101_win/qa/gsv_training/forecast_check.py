"""Drive the local predictor, actual TTS and recognition, approval gates and Live2D."""

import json
from pathlib import Path
import shutil
import sys
import tempfile
from threading import Event
import time
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parent))
from verify import AREA, fixtures
from relevance import check
from native_app.interaction.flow import Timeline
from native_app.interaction.studio import Studio
from native_app.interaction.models import LocalModels
from native_app.interaction.speech import Speech
from native_app.live2d.room import Room


class Measured(LocalModels):
    def __init__(self, root):
        super().__init__(root)
        self.calls = []
        self.entered = Event()

    def synthesize(self, text, *args, **kwargs):
        self.calls.append(text)
        self.entered.set()
        return super().synthesize(text, *args, **kwargs)


def run():
    base = Path(tempfile.mkdtemp(prefix="prediction-", dir=AREA))
    start = time.perf_counter()

    def log(event, **fields):
        row = dict(event=event, t=round(time.perf_counter() - start, 3), **fields)
        with (base / "evidence.jsonl").open("a", encoding="utf8") as fp:
            fp.write(json.dumps(row, ensure_ascii=False) + "\n")
        print(json.dumps(row, ensure_ascii=False), flush=True)

    def wait(check, seconds=150):
        limit = time.monotonic() + seconds
        while not check():
            if errors or time.monotonic() > limit:
                raise AssertionError(errors or "等待超时")
            time.sleep(0.008)

    workspace = base / "workspace"
    inbox = workspace / "VoiceInbox"
    inbox.mkdir(parents=True)
    ref = fixtures()[0]
    shutil.copyfile(ref["path"], inbox / "approved.wav")
    studio = Studio(workspace, base / "voice")
    models = Measured(studio.root)
    clock = Timeline()
    room = Room(workspace)
    sync = Event()
    errors = []

    def stage(op, **args):
        result = room.call(op, **args)
        if op == "speech.sync":
            assert result["ok"] and not result.get("suppressed")
            sync.set()
        return result

    def tell(message, e=None):
        if e:
            errors.append(message + ": " + str(e))
        log("notification", message=message)

    speech = Speech(studio, models, clock, stage, tell)
    try:
        log("start", run=base.name, sink="Silent")
        room.call("runtime.start")
        (clip,) = studio.ingest("approved.wav", rights=True, denoise=False, normalize=False)
        studio.label(clip["id"], ref["text"], "zh", "自然", True)
        studio.reference(clip["id"])
        speech.train()
        ticket = clock.begin(uuid4().hex, "relevance", "fish")
        result = check(speech, ticket)
        assert not models.calls and not sync.is_set() and not speech.library.rows
        log("relevance", **result, syntheses=len(models.calls), unconfirmed_silent=True)
        speech.cancel(ticket)
        question = "再检查一次"
        text = "好的，我先检查一下。"
        ranked = speech.net.rank(question, 1)[0]
        assert ranked["text"] == text
        log("prediction", score=ranked["score"], text=text, training=speech.net.report)
        # No audio or transcript, only loading local model weights.
        begin = time.perf_counter()
        models.prepare_tts(ref=studio.snapshot()["ref"])
        log("tts_ready", seconds=round(time.perf_counter() - begin, 3))
        begin = time.perf_counter()
        name = models.prepare_asr()
        log("asr_ready", recognizer=name, seconds=round(time.perf_counter() - begin, 3))
        for attempt in ("running", "ready"):
            ticket = clock.begin(uuid4().hex, "acceptance", "fish")
            count = len(models.calls)
            models.entered.clear()
            sync.clear()
            speech.forecast(ticket, question, 0.25)
            wait(models.entered.is_set)
            if attempt == "ready":
                wait(speech.speculation.done)
                assert any(r["state"] == "ready" for r in speech.status()["queue"])
            assert not sync.is_set() and not speech.library.rows
            before = time.perf_counter()
            speech.say(ticket, text)
            wait(sync.is_set)
            ms = round(1000 * (time.perf_counter() - before), 1)
            assert models.calls[count:] == [text] and speech.route == "forecast"
            assert not speech.library.rows
            log(
                "confirmed",
                when=attempt,
                syntheses=len(models.calls) - count,
                route=speech.route,
                after_confirm_ms=ms,
                library_rows=len(speech.library.rows),
            )
            speech.cancel(ticket)
            wait(speech.job.done, 3)
            assert not room.call("state.get")["active"] and not speech.player.active
        ticket = clock.begin(uuid4().hex, "cancel", "fish")
        speech.forecast(ticket, question, 0.25)
        wait(speech.speculation.done)
        assert speech.status()["queue"] and not speech.player.active
        speech.cancel(ticket)
        assert not speech.status()["queue"]
        speech.say(ticket, text)
        assert not speech.player.active and not speech.library.rows
        log("done", stale_ignored=True, unconfirmed_silent=True, errors=errors)
    finally:
        speech.close()
        studio.close()
        room.close()


if __name__ == "__main__":
    run()
