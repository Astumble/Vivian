"""Start the authenticated Vivian host and drive the speech library through its real HTTP API."""

import argparse, json, threading, shutil, time, tempfile, os, sys, secrets, hashlib
from pathlib import Path
from http.server import ThreadingHTTPServer
from urllib.request import build_opener, ProxyHandler, Request

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [
    str(ROOT / p) for p in (".", "app", "app/src", "harness/python/sdk/src", "qa/interaction")
]
from qa.gsv_training.fixtures import load_clips
from soak import resource
from native_app.interaction.library import scope
from native_app.interaction.audio import Silent
from native_app.commercial import _desktop_handler
from native_app.clients import install
from vivian_agent.service import LocalService
from vivian_agent.bootstrap.workspace import close_workbench


def run(seconds, out, tmp, monitor=False):
    sampler_done = threading.Event()
    sampler = None
    start = None

    def log(**r):
        with out.open("a", encoding="utf8") as stream:
            print(
                json.dumps(
                    dict(
                        r,
                        **resource(),
                        at=time.strftime("%Y-%m-%dT%H:%M:%S%z"),
                        elapsed=round(time.perf_counter() - start, 3) if start else 0,
                    ),
                    ensure_ascii=False,
                ),
                file=stream,
            )

    area = tmp / "workspace"
    inbox = area / "VoiceInbox"
    inbox.mkdir(parents=True)
    os.environ.update(
        VIVIAN_HOME=str(tmp / "data"),
        VIVIAN_API_KEY="",
        VIVIAN_LEARN="0",
        VIVIAN_BASE_URL="http://127.0.0.1:1",
    )
    service = LocalService(area, host_url="http://127.0.0.1:1")
    service.dispatcher = None
    install(service.workbench)
    token = secrets.token_urlsafe(32)
    handler = _desktop_handler(service, token)
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=server.serve_forever, args=(0.1,), daemon=True).start()
    opener = build_opener(ProxyHandler({}))

    def call(op, **args):
        req = Request(
            f"http://127.0.0.1:{server.server_port}/desktop/interaction",
            data=json.dumps(dict(version=1, op=op, args=args)).encode(),
            headers={"Content-Type": "application/json", "X-Fusion-Session": token},
        )
        with opener.open(req, timeout=6) as f:
            result = json.load(f)
        assert result["ok"], result.get("error")
        return result

    try:
        source = ROOT / "reports/gsv_training/samples/fixture-01.wav"
        sample = load_clips()[0]
        shutil.copyfile(source, inbox / "sample.wav")
        call("runtime.start")
        handler.companion.call("runtime.start")
        host = handler.interaction.live
        (clip,) = call("voice.import", filename="sample.wav", rights=True)["clips"]
        call(
            "voice.label",
            clip=clip["id"],
            text=sample["text"],
            lang="zh",
            emotion="自然",
            approved=True,
        )
        call("voice.reference", clip=clip["id"])
        settings = host.studio.snapshot()
        dst = host.root / "validated.wav"
        text = "你好，今天我们一起检查声音。"
        host.models.synthesize(text, settings["ref"], dst, weights=settings["weights"])
        transcript = host.models.transcribe(dst)
        fixture = dict(
            tts_pid=host.models.tts.proc.pid,
            asr_pid=host.models.asr.proc.pid,
            sha256=hashlib.sha256(dst.read_bytes()).hexdigest(),
            asr=host.models.recognizer,
        )
        host.models.close()
        row = host.speech.library.screen(
            scope(settings, "自然"), text, "自然", dst, transcript, settings["ref"]["path"]
        )
        assert row["quality"]["status"] == "pass", row
        call("library.approve", item=row["id"], confirm=True)
        call("predict.train")
        for _ in range(100):
            if call("state.get")["output"]["network"]:
                break
            time.sleep(0.05)
        assert call("predict.rank", query="你好")["candidates"][0]["text"] == "你好。"
        start = time.perf_counter()
        hashes = {
            p.name: hashlib.sha256(p.read_bytes()).hexdigest()
            for p in (ROOT / "app/native_app/interaction").glob("*.py")
        }
        log(
            event="start",
            fixture=fixture,
            seconds=seconds,
            pid=os.getpid(),
            quality=row["quality"],
            files=hashes,
            net=host.speech.net.report,
            sink="Silent",
            speaker=False,
        )
        if monitor:
            from session_resources import sample_host

            sampler = threading.Thread(
                target=sample_host,
                args=(host, sampler_done, start, out.with_suffix(".resources.jsonl")),
                daemon=True,
            )
            sampler.start()
        count = errors = 0
        while time.perf_counter() - start < seconds:
            count += 1
            before = time.perf_counter()
            try:
                state = call("state.get")
                assert not state["output"]["speaker"] and state["input"]["mode"] == "off"
                assert host.speech.player.sink is Silent
                result = call("dialog.decide", text="为什么", addressed=bool(count % 2))
                assert result["decision"]["action"] == ("deep" if count % 2 else "silent")
                assert call("predict.rank", query="谢谢")["candidates"][0]["text"] == "不客气。"
                base = handler.companion.call("state.get")["seq"]
                stamp = time.perf_counter()
                call("speech.say", text=text)
                while time.perf_counter() - stamp < 2:
                    packet = handler.companion.stage.packet
                    if packet["seq"] > base and packet.get("envelope"):
                        break
                    time.sleep(0.003)
                delay = (time.perf_counter() - stamp) * 1000
                assert (
                    host.speech.route == "library"
                    and packet["seq"] > base
                    and packet["duration"] > 1
                )
                time.sleep(0.13)
                diff = abs(time.time() - packet["started"] - host.speech.player.position) * 1000
                if count % 5:
                    stop_started = time.perf_counter()
                    call("speech.stop")
                    while host.speech.player.active and time.perf_counter() - stop_started < 1:
                        time.sleep(0.002)
                    halt = (time.perf_counter() - stop_started) * 1000
                else:
                    host.speech.job.result(timeout=8)
                    halt = None
                ended = time.perf_counter()
                # A packet is published after the sink reports its position. Measure that
                # residual tail against the agreed 100 ms, including wake-up overhead.
                while (
                    handler.companion.call("state.get")["active"]
                    and time.perf_counter() - ended < 0.1
                ):
                    time.sleep(0.001)
                tail = (time.perf_counter() - ended) * 1000
                assert not host.speech.player.active, "sink did not release"
                assert not handler.companion.call("state.get")["active"] and tail <= 100, (
                    "mouth tail",
                    tail,
                )
                log(
                    event="cycle",
                    cycle=count,
                    start_ms=round(delay, 3),
                    clock_diff_ms=round(diff, 3),
                    stop_ms=halt,
                    tail_ms=round(tail, 3),
                    seq=packet["seq"],
                )
            except Exception as e:
                log(event="failure", cycle=count, error=repr(e), line=e.__traceback__.tb_lineno)
                errors += 1
                call("speech.stop")
                if errors >= 5:
                    break
            time.sleep(
                max(
                    0,
                    min(
                        6 - (time.perf_counter() - before), seconds - (time.perf_counter() - start)
                    ),
                )
            )
        call("runtime.stop")
        assert not call("state.get")["running"]
        log(event="end", cycles=count, failures=errors)
        return errors
    finally:
        sampler_done.set()
        if sampler:
            sampler.join(4)
        server.shutdown()
        server.server_close()
        handler.interaction.close()
        handler.companion.close()
        close_workbench(service.workbench)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--seconds", type=int, default=3660)
    parser.add_argument("--resources", action="store_true")
    opt = parser.parse_args()
    prefix = "profiled-" if opt.resources else "session-"
    target = ROOT / "reports/interaction" / time.strftime(prefix + "%Y%m%d-%H%M%S.jsonl")
    if target.exists():
        raise FileExistsError(target)
    print(target, flush=True)
    with tempfile.TemporaryDirectory(prefix="vivian-session-") as folder:
        raise SystemExit(bool(run(opt.seconds, target, Path(folder), opt.resources)))
