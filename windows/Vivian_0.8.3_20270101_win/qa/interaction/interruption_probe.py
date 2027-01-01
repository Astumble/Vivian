"""B21: actual local audio clock, synthetic detection callbacks and no hardware."""

import json
import math
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from threading import Event
from time import perf_counter

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / p) for p in (".", "app", "app/src", "harness/python/sdk/src")]
from native_app.interaction.audio import Silent
from native_app.clients import install
from native_app.commercial import _desktop_handler
from qa.gsv_training.fixtures import load_clips
from vivian_agent.bootstrap.workspace import close_workbench
from vivian_agent.service import LocalService


def verify(tmp: Path) -> None:
    os.environ.update(
        VIVIAN_HOME=str(tmp / "data"),
        VIVIAN_API_KEY="",
        VIVIAN_LEARN="0",
        VIVIAN_BASE_URL="http://127.0.0.1:1",
    )
    service = LocalService(tmp / "workspace", host_url="http://127.0.0.1:1")
    install(service.workbench)
    service.dispatcher = None
    handler = _desktop_handler(service, "local-test")
    sample = Path(load_clips()[0]["path"])
    results = []
    try:
        state = handler.interaction.request(dict(version=1, op="runtime.start", args={}))
        assert state["ok"]
        s = handler.interaction.live
        s.prefs["interrupt"] = True
        for j in range(20):
            entered, paused, resumed, closed = (Event() for _ in range(4))
            moments = {}

            class Clock(Silent):
                def __enter__(self):
                    super().__enter__()
                    entered.set()
                    return self

                def pause(self, value):
                    super().pause(value)
                    if value:
                        moments["pause"] = perf_counter()
                        paused.set()
                    else:
                        resumed.set()

                def __exit__(self, *args):
                    moments["stop"] = perf_counter()
                    closed.set()

            s.speech.player.sink = Clock
            ticket = s.new(task="silent")
            s.speech.audition(ticket, sample, "本地合成演练")
            assert entered.wait(4)
            detected = perf_counter()
            s.barge()
            assert paused.wait(2)
            pause_ms = (moments["pause"] - detected) * 1000
            s.release_barge()
            assert resumed.wait(2)
            assert s.timeline.valid(ticket) and not ticket.paused.is_set()
            paused.clear()
            s.barge()
            assert paused.wait(2)
            requested = perf_counter()
            s.controls.live("薇薇安，全部停止", None)
            assert closed.wait(2)
            s.speech.job.result(timeout=3)
            stop_ms = (moments["stop"] - requested) * 1000
            assert not s.timeline.valid(ticket) and not s.speech.player.active
            assert not s.controls.token and not s.desk.grants and s.speech.player.sink is Silent
            results.append(
                dict(
                    trial=j + 1,
                    pause_ms=round(pause_ms, 3),
                    stop_ms=round(stop_ms, 3),
                    recovered=True,
                    revoked=True,
                )
            )
        p95 = {
            k: sorted(item[k] for item in results)[math.ceil(len(results) * 0.95) - 1]
            for k in ("pause_ms", "stop_ms")
        }
        print(
            json.dumps(
                dict(
                    pid=os.getpid(),
                    sink="Silent",
                    input="synthetic callbacks",
                    trials=results,
                    p95=p95,
                )
            )
        )
        assert p95["pause_ms"] <= 300 and p95["stop_ms"] <= 150
    finally:
        handler.interaction.close()
        handler.companion.close()
        close_workbench(service.workbench)


if __name__ == "__main__":
    with TemporaryDirectory(prefix="vivian-interrupt-") as folder:
        verify(Path(folder))
