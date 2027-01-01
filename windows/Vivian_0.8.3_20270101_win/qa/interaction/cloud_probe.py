"""Delayed local inference, real loopback HTTP, offline ASR, quality and silent sink."""

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import shutil
import sys
import threading
import time

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / p) for p in (".", "app", "app/src", "harness/python/sdk/src")]
from qa.gsv_training.fixtures import load_clips
from native_app.interaction.flow import Timeline
from native_app.interaction.audio import Silent
from native_app.interaction.speech import Speech
from native_app.interaction.library import Cloud, scope
from native_app.interaction.studio import Studio
from native_app.interaction.models import LocalModels
from native_app.live2d.profile import save

out = ROOT / "reports/interaction" / time.strftime("cloud-%Y%m%d-%H%M%S")
inbox = out / "workspace" / "VoiceInbox"
inbox.mkdir(parents=True)
vault = out / "vault"
sample = load_clips()[0]
fixture = ROOT / "reports/gsv_training/samples/fixture-01.wav"
shutil.copyfile(fixture, inbox / "fixture.wav")
clipdata = fixture.read_bytes()
studio = Studio(inbox.parent, vault)
model = LocalModels(vault)
timeline = Timeline()
requests = []
events = []
report = {"destination": "loopback only", "requests": requests, "events": events}


def log(name, **values):
    events.append(dict(name=name, elapsed=round(time.perf_counter() - start, 3), **values))
    save(out / "report.json", report)


class Handler(BaseHTTPRequestHandler):
    def do_POST(self):
        requests.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
        log("request")
        self.send_response(200)
        self.send_header("Content-Type", "audio/wav")
        self.send_header("Content-Length", str(len(clipdata)))
        self.end_headers()
        self.wfile.write(clipdata)


def slow(text, ref, path, *args, **kw):
    # Emulate CPU code that returns audio after the assigned time budget.
    time.sleep(1.8)
    path.write_bytes(clipdata)
    log("late_local")


def stage(op, **args):
    log(op)
    return dict(ok=True)


start = time.perf_counter()
engine = Speech(studio, model, timeline, stage, lambda line, *args: log(line))
try:
    (clip,) = studio.ingest("fixture.wav", rights=True)
    studio.label(clip["id"], sample["text"], "zh", "自然", True)
    studio.reference(clip["id"])
    key = scope(studio.snapshot(), "自然")
    model.synthesize = slow
    model.prepare_asr()
    assert engine.player.sink is Silent
    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        t = threading.Thread(target=server.serve_forever, daemon=True)
        t.start()
        try:
            engine.cloud = Cloud(f"http://127.0.0.1:{server.server_port}/speak", "fixture", key, test=True)
            engine.local_budget = 1.0
            start = time.perf_counter()
            ticket = timeline.begin("first", "loopback", "fish")
            engine.say(ticket, sample["text"], cloud_consent=True)
            engine.job.result(120)
            assert requests == [dict(text=sample["text"], voice="fixture", format="wav")]
            assert engine.route == "cloud" and len(engine.library.rows) == 1
            (row,) = engine.library.rows.values()
            assert row["source"] == "cloud" and not row["approved"] and row["quality"]["status"] == "pass"
            report["quality"] = row["quality"]
            assert sum(e["name"] == "speech.sync" for e in events) == 1
            report["fallback_seconds"] = next(e["elapsed"] for e in events if e["name"] == "request")
            assert 1.0 <= report["fallback_seconds"] < 1.6
            ticket = timeline.begin("second", "loopback", "fish")
            engine.say(ticket, sample["text"], cloud_consent=False)
            engine.job.result(60)
            assert len(requests) == 1 and engine.route == "local"
            log("unapproved_local_only")
            ticket = timeline.begin("third", "loopback", "fish")
            engine.say(ticket, sample["text"], cloud_consent=True)
            time.sleep(0.2)
            engine.cancel()
            engine.job.result(2)
            time.sleep(2)
            assert len(requests) == 1 and len(engine.library.rows) == 2 and not engine.player.active
            log("stopped_without_new_request")
            report.update(ok=True, total_requests=len(requests), output="silent", recognizer=model.recognizer)
            save(out / "report.json", report)
            print(out, report["fallback_seconds"])
        finally:
            server.shutdown()
            t.join(2)
finally:
    engine.close()
    studio.close()
