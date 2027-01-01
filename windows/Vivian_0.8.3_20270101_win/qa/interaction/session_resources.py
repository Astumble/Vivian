"""Sampler for the isolated, silent library workload. No UI, titles or user processes."""

import json
import os
from pathlib import Path
from threading import Event
import time
import win32api
import win32pdh as pdh
from soak import resource


def gpu(pid: int) -> dict:
    query = None
    try:
        _, instances = pdh.EnumObjectItems(None, None, "GPU Process Memory", pdh.PERF_DETAIL_WIZARD)
        names = [s for s in instances if s.startswith(f"pid_{pid}_")]
        query = pdh.OpenQuery()
        counters = []
        for instance in names:
            for stat in ["Shared Usage", "Dedicated Usage"]:
                name = pdh.MakeCounterPath((None, "GPU Process Memory", instance, None, 0, stat))
                counters.append(pdh.AddEnglishCounter(query, name))
        amount = 0
        if counters:
            pdh.CollectQueryData(query)
            amount = sum(pdh.GetFormattedCounterValue(c, pdh.PDH_FMT_LARGE)[1] for c in counters)
        return dict(gpu_mib=round(amount / 1048576, 2), gpu_instances=len(names))
    except Exception:
        return dict(gpu_mib=None, gpu_instances=None)
    finally:
        if query:
            pdh.CloseQuery(query)


def sample_host(session, stop: Event, start: float, path: Path) -> None:
    pid = os.getpid()
    deadline = start
    with path.open("x", encoding="utf8") as stream:
        while not stop.is_set():
            current = time.perf_counter()
            children = [
                p.pid
                for p in [
                    session.models.tts.proc,
                    session.models.asr.proc,
                    session.controls.camera.proc,
                ]
                if p and p.poll() is None
            ]
            data = dict(
                pid=pid,
                elapsed=round(current - start, 3),
                **resource(),
                **gpu(pid),
                free_mib=win32api.GlobalMemoryStatusEx()["AvailPhys"] // 1048576,
                forecasts=len(session.speech.forecasts),
                steps=len(session.desk.steps),
                audio_job=int(bool(session.speech.job and not session.speech.job.done())),
                children=children,
            )
            print(json.dumps(data), file=stream, flush=True)
            deadline += 1
            stop.wait(max(0, deadline - time.perf_counter()))
