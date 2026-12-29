"""Bounded, isolated PCM → Room v1 soak. Use --seconds 3660 for acceptance."""

import argparse
import ctypes
import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
import time
from urllib.request import Request, build_opener, ProxyHandler
import win32api
import win32process
import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / p) for p in (".", "app/src", "app", "harness/python/sdk/src")]
from native_app.interaction import audio, flow
from native_app.live2d import room, policy, stage


def resource():
    used = win32process.GetProcessMemoryInfo(win32api.GetCurrentProcess())
    handles = ctypes.c_ulong()
    ctypes.windll.kernel32.GetProcessHandleCount(ctypes.c_void_p(-1), ctypes.byref(handles))
    return dict(
        working_mb=round(used["WorkingSetSize"] / 1048576, 2),
        private_mb=round(used["PagefileUsage"] / 1048576, 2),
        handles=handles.value,
        cpu=round(time.process_time(), 3),
        threads=threading.active_count(),
    )


def run(seconds, report):
    report.parent.mkdir(parents=True, exist_ok=True)
    start = time.perf_counter()

    def log(**row):
        row.update(
            at=time.strftime("%Y-%m-%dT%H:%M:%S%z"),
            elapsed=round(time.perf_counter() - start, 3),
            **resource(),
        )
        with report.open("a", encoding="utf8") as f:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")

    files = {
        mod.__name__: hashlib.sha256(Path(mod.__file__).read_bytes()).hexdigest()
        for mod in (audio, flow, room, policy, stage)
    }
    log(event="start", files=files, seconds=seconds, pid=os.getpid(), sink="Silent")
    with tempfile.TemporaryDirectory(prefix="vivian-soak-") as tmp:
        path = Path(tmp) / "tone.wav"
        audio.write_wav(path, 16000, 0.22 * np.sin(np.arange(8000) * 0.19))
        service = room.Room(tmp)
        clock = flow.Timeline()
        player = audio.Player(clock, service.call, audio.Silent)
        n = failures = 0
        opener = build_opener(ProxyHandler({}))
        try:
            port = service.call("runtime.start")["port"]
            while time.perf_counter() - start < seconds:
                n += 1
                begin = time.perf_counter()
                turn = clock.begin("sample" + str(n), "soak", "fish")
                try:
                    decision = flow.decide("你好" if n % 2 else "请详细解释一下", hits=n % 3)
                    service.call("motion.perform", scene=decision["scene"], turn=turn.turn)
                    ready = threading.Event()
                    before = time.perf_counter()
                    worker = threading.Thread(target=player.play, args=(turn, path, ready.set))
                    worker.start()
                    assert ready.wait(2)
                    loaded = (time.perf_counter() - before) * 1000
                    req = Request(
                        f"http://127.0.0.1:{port}/event?0", headers={"X-Vivian-Stage": service.stage.key}
                    )
                    with opener.open(req, timeout=2) as stream:
                        packet = json.load(stream)
                    assert packet["seq"] == player.sync["seq"] and max(packet["envelope"]) > 0.4
                    drift = abs(
                        (time.time() - packet["started"] - packet.get("voiceStart", 0)) - player.position
                    )
                    if n % 3:
                        time.sleep(0.06)
                        cancel = time.perf_counter()
                        assert player.stop(turn)
                        worker.join(2)
                        delay = (time.perf_counter() - cancel) * 1000
                        assert not service.call("state.get")["active"] and not player.play(turn, path)
                    else:
                        worker.join(2)
                        delay = None
                    assert not worker.is_alive()
                    log(
                        event="cycle",
                        cycle=n,
                        start_ms=round(loaded, 3),
                        stop_ms=delay,
                        clock_diff_ms=round(drift * 1000, 3),
                        seq=packet["seq"],
                        decision=decision["action"],
                    )
                except Exception as e:
                    player.stop()
                    failures += 1
                    log(event="failure", cycle=n, error=repr(e))
                time.sleep(
                    max(0, min(5 - (time.perf_counter() - begin), seconds - (time.perf_counter() - start)))
                )
        finally:
            player.stop()
            service.close()
        log(event="end", cycles=n, failures=failures)
        return failures


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--seconds", type=int, default=3660)
    args = parser.parse_args()
    target = ROOT / "reports/interaction" / time.strftime("soak-%Y%m%d-%H%M%S.jsonl")
    print(target, flush=True)
    raise SystemExit(bool(run(args.seconds, target)))
