"""Actual chat host and CPU synthesis with a 1s budget. Both external roles use localhost fixtures."""
# ruff: noqa: E402 - bind to the bundled application and its offline test transports first

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import shutil
import sys
import tempfile
from threading import Thread
import time

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [
    str(ROOT / p)
    for p in (".", "app", "app/src", "tests", "harness/python/sdk/src", "harness/python/sdk/tests")
]
from pytest import MonkeyPatch
from test_commands_runtime import _ModelServer, _Completion
from test_workbench import configure, run_turn
from native_app.commercial import _desktop_handler
from native_app.clients import install
from native_app.interaction.audio import Silent
from native_app.interaction.library import Cloud, scope
from vivian_agent.service import LocalService
from vivian_agent.bootstrap.workspace import close_workbench

BASE = ROOT / "reports/gsv_training"
SOURCE = BASE / "samples/fixture-01.wav"
LINE = json.loads((BASE / "clips.json").read_text(encoding="utf8"))[0]["text"]


def run():
    out = Path(tempfile.mkdtemp(prefix="fallback-", dir=BASE))
    print(out.name, flush=True)
    start = time.perf_counter()
    requests = []

    def elapsed():
        return round(time.perf_counter() - start, 4)

    def record(step, **info):
        row = dict(event=step, seconds=elapsed(), **info)
        with (out / "events.jsonl").open("a", encoding="utf8") as stream:
            print(json.dumps(row, ensure_ascii=False), file=stream)
        print(row, flush=True)

    def wait(predicate, seconds=12):
        until = time.monotonic() + seconds
        while not predicate():
            if time.monotonic() > until:
                raise TimeoutError(str(predicate.__code__.co_firstlineno))
            time.sleep(0.01)

    class Endpoint(BaseHTTPRequestHandler):
        def do_POST(self):
            assert self.path == "/voice" and "Authorization" not in self.headers
            payload = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            assert payload == dict(voice="fixture", text=LINE, format="wav")
            requests.append(elapsed())
            record("request", keys=sorted(payload), synthetic=True, local_only=True)
            data = SOURCE.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "audio/wav")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *args):
            pass

    def exercise(host, server):
        def call(op, **args):
            r = host.interaction.request(dict(version=1, op=op, args=args))
            assert r.get("ok"), r
            return r

        host.companion.call("runtime.start")
        call("runtime.start")
        s = host.interaction.live
        engine = s.speech
        assert not s.listener.open and engine.player.sink is Silent
        inbox = s.wb.workspace / "VoiceInbox"
        inbox.mkdir(parents=True)
        shutil.copyfile(SOURCE, inbox / "ref.wav")
        (row,) = call("voice.import", filename="ref.wav", rights=True)["clips"]
        call("voice.label", clip=row["id"], text=LINE, lang="zh", emotion="自然", approved=True)
        call("voice.reference", clip=row["id"])
        key = scope(s.studio.snapshot(), "自然")
        call("settings.set", read_aloud=True)
        wait(lambda: not engine.warming.is_alive(), 180)
        assert s.models.tts.proc and s.models.asr.proc
        record("warmed", recognizer=s.models.recognizer, speaker=False)
        engine.cloud = Cloud(
            f"http://127.0.0.1:{server.server_port}/voice", "fixture", key, test=True
        )
        engine.local_budget = 1.0
        call("cloud.reserve", texts=[LINE], confirm=True)
        assert call("state.get")["output"]["reserved"] == [LINE]
        starts = []
        synth = s.models.synthesize

        def measured(*args, **kw):
            starts.append(elapsed())
            return synth(*args, **kw)

        s.models.synthesize = measured
        state, _ = run_turn(s.wb, "请播报本次离线联调的验证提示")
        assert state["status"] == "completed" and state["text"] == LINE
        wait(lambda: len(requests) or (engine.job and engine.job.done()), 12)
        assert len(requests) == len(starts) == 1 and not engine.status()["reserved"]
        wait(lambda: engine.player.active and call("state.get")["stage"]["mouth_remaining_ms"] > 0)
        metrics = call("state.get")
        assert engine.player.active.turn == state["turn_id"]
        assert metrics["output"]["route"] == "cloud" and metrics["output"]["sync"]["ok"]
        (candidate,) = engine.library.rows.values()
        assert candidate["source"] == "cloud" and not candidate["approved"]
        assert candidate["quality"]["status"] == "pass"
        record(
            "adopted",
            route=engine.route,
            same_turn=True,
            voice_match=round(candidate["quality"]["speaker"]["score"], 4),
            quality=candidate["quality"]["status"],
            approved=False,
            local_budget_s=engine.local_budget,
            elapsed_after_tts_s=round(requests[0] - starts[0], 4),
            stage=metrics["stage"],
        )
        old = engine.job
        old.result(12)
        assert not engine.player.active
        assert len(requests) == 1 and len(engine.library.rows) == 1

        def unavailable(*args, **kw):
            raise RuntimeError("复验本机不可用且授权已用完")

        s.models.synthesize = unavailable
        repeat, _ = run_turn(s.wb, "请重新读出测试内容，核对一次性授权")
        assert repeat["status"] == "completed"
        wait(lambda: engine.job is not old)
        engine.job.result(8)
        assert engine.route == "text" and len(requests) == 1
        assert not engine.player.active
        record("exhausted", second_reply=engine.route, cloud_requests=len(requests))
        call("cloud.reserve", texts=[LINE], confirm=True)
        call("settings.set", dnd=True)
        assert not engine.status()["reserved"]
        call("all.stop")
        assert not engine.cloud
        record("done", stops_revoke=True, dnd_clears=True, mic=False, external_calls=0)

    with (
        ThreadingHTTPServer(("127.0.0.1", 0), Endpoint) as server,
        _ModelServer([_Completion(LINE), _Completion(LINE)]) as model,
        MonkeyPatch.context() as env,
    ):
        configure(env, out, model)
        for key in ("VIVIAN_VOICE_URL", "VIVIAN_VOICE_ID", "VIVIAN_VOICE_KEY"):
            env.delenv(key, raising=False)
        service = LocalService(out / "workspace", host_url="http://127.0.0.1:1")
        service.dispatcher = None
        install(service.workbench)
        host = _desktop_handler(service, "fixture")
        thread = Thread(target=server.serve_forever, args=(0.1,), daemon=True)
        thread.start()
        try:
            exercise(host, server)
        finally:
            host.interaction.close()
            host.companion.close()
            close_workbench(service.workbench)
            server.shutdown()
            thread.join(2)


if __name__ == "__main__":
    run()
