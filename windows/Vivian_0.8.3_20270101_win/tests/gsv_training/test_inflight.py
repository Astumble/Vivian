"""A helper models a slow CPU, with a real generated WAV through both QC gates."""

from pathlib import Path
import json
import shutil
import threading
import time

from native_app.interaction.flow import Timeline
from native_app.interaction.speech import Speech
from native_app.interaction.studio import Studio


class SlowModel:
    def __init__(self, source, line):
        self.source = source
        self.line = line
        self.started = threading.Event()
        self.release = threading.Event()
        self.calls = 0

    def synthesize(self, text, ref, path, weights, *, lang, stop, seed):
        self.calls += 1
        assert text == self.line
        self.started.set()
        while not self.release.wait(0.01):
            if stop():
                raise InterruptedError()
        if stop():
            raise InterruptedError()
        shutil.copyfile(self.source, path)

    def transcribe(self, path, lang, stop):
        return self.line

    def close(self):
        self.release.set()


def prepare(tmp_path):
    area = Path(__file__).resolve().parents[2] / "reports/gsv_training"
    line = json.loads((area / "clips.json").read_text(encoding="utf8"))[0]["text"]
    reference = area / "samples/fixture-01.wav"
    inbox = tmp_path / "work/VoiceInbox"
    inbox.mkdir(parents=True)
    shutil.copyfile(reference, inbox / reference.name)
    studio = Studio(inbox.parent, tmp_path / "voice")
    (row,) = studio.ingest(reference.name, rights=True)
    studio.label(row["id"], line, "zh", "自然", True)
    studio.reference(row["id"])
    models = SlowModel(reference, line)
    clock = Timeline()
    sync = threading.Event()

    def stage(op, **kw):
        if op == "speech.sync":
            sync.set()
        return dict(ok=True)

    speech = Speech(studio, models, clock, stage, lambda *events: None)
    speech.net.rank = lambda q, n: [dict(text=line, score=0.97)]
    return speech, models, clock.begin("turn", "qa", "fish"), sync


def test_same_reply_adopts_running_forecast_once(tmp_path):
    speech, models, ticket, sync = prepare(tmp_path)
    try:
        speech.forecast(ticket, "你好", 1)
        assert models.started.wait(2)
        assert not sync.is_set() and not speech.library.rows
        speech.say(ticket, models.line)
        time.sleep(0.12)
        models.release.set()
        assert sync.wait(6)
        assert models.calls == 1
        assert speech.route == "forecast"
        assert not speech.library.rows
    finally:
        speech.close()


def test_cancellation_during_adoption_never_revives_speech(tmp_path):
    speech, models, ticket, sync = prepare(tmp_path)
    try:
        speech.forecast(ticket, "你好", 1)
        assert models.started.wait(2)
        speech.say(ticket, models.line)
        time.sleep(0.1)
        speech.cancel(ticket)
        models.release.set()
        speech.job.result(timeout=2)
        speech.speculation.result(timeout=2)
        assert not sync.is_set() and not speech.library.rows
        assert not speech.forecasts.items and not speech.player.active
    finally:
        speech.close()


def test_model_warmup_is_quiet_and_streams_no_data(tmp_path):
    speech, models, ticket, sync = prepare(tmp_path)
    started = threading.Event()

    def ready(weights, stop, ref):
        assert not stop()
        assert ref["text"] == models.line
        started.set()

    models.prepare_tts = ready
    models.prepare_asr = lambda **kwargs: "paraformer"
    try:
        assert not started.is_set()
        speech.warm(True)
        assert started.wait(1)
        speech.warm(False)
        assert not sync.is_set() and not models.calls and not speech.library.rows
    finally:
        speech.close()


def test_forecast_shares_the_deadline_of_a_confirmed_reply(tmp_path):
    from native_app.interaction.library import scope

    speech, models, ticket, sync = prepare(tmp_path)
    entered = threading.Event()

    class SameVoice:
        key = scope(speech.studio.snapshot(), "自然")

        def synthesize(self, key, text, dest, consent):
            assert key == self.key and text == models.line and consent is True
            entered.set()
            shutil.copyfile(models.source, dest)

    try:
        speech.local_budget = 0.18
        speech.cloud = SameVoice()
        speech.forecast(ticket, "你好", 1)
        assert models.started.wait(2)
        speech.say(ticket, models.line, cloud_consent=True)
        assert entered.wait(0.75)
        assert sync.wait(4)
        assert models.calls == 1 and speech.route == "cloud"
    finally:
        speech.close()
