"""Offline smoke run with prescribed coordinates, never a model-quality benchmark."""
import json
from pathlib import Path
from statistics import median, quantiles
import sys
from tempfile import TemporaryDirectory
from time import perf_counter_ns
import tracemalloc

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "app/src"))

from contracts.v1 import Scope
from vivian_agent.application.memory import Memory
from vivian_agent.application.memory_lab import build_id
from vivian_agent.application.memory_v7.encoder import LocalEncoder


def fixed(text):
    if "冒字" in text or "首字" in text:
        return (1., 0., 0.)
    if "混合" in text:
        return (1., 1., 0.)
    return (0., 1., 0.)


def timed(fn, *args):
    start = perf_counter_ns()
    result = fn(*args)
    return result, round((perf_counter_ns() - start) / 1e6, 3)


def measure(path):
    m = Memory(path, "demo")
    scope = Scope(version="1", project_id="demo", readable=("demo",), writable=("demo",),
                  purpose="learn", privacy=2, policy_version="synthetic")
    encoder = LocalEncoder(scope, "fixed", "v1", 3, fixed, fixed)
    m.record("time", "性能", "首字延迟")
    m.record("audio", "音效", "采样率")
    m.record("mix", "混合", "综合")
    query = "多久开始冒字"
    snapshot, build_ms = timed(m.vectors.rebuild, encoder)
    initial, cold = timed(m.dense.search, query, encoder)
    warm = [timed(m.dense.search, query, encoder)[1] for _ in range(20)]
    first = m.forest.grow(snapshot, roots=["time", "audio"])
    event = m.feedback("mix", "time", "audio", source="user")
    learned, incremental = timed(m.projection.train, snapshot)
    corrected = m.forest.view(snapshot)
    m.retract(event)
    restored = m.forest.view(snapshot)
    lab = m.replay(scope.model_copy(update={"purpose": "research", "writable": ()}), maturity=4)
    shadow = {}
    for name in ("dense", "projection", "forest"):
        lab.grant("E4", name)
        shadow[name] = lab.shadow(name)
        lab.revoke("E4", name)
    return dict(build=build_id(), dataset="fixed-3-v1", encoder=encoder.encoder_id, dimension=3,
                seed=None, external_cost=0, build_ms=build_ms, first_ms=cold,
                median_ms=median(warm), p95_ms=quantiles(warm, n=20, method="inclusive")[-1],
                sparse=[h["id"] for h in m.search(query)],
                combined=[h["id"] for h in initial["hits"]], updates=learned["updates"],
                incremental_ms=incremental, shadow=shadow,
                membership=[s["members"]["mix"] for s in (first, corrected, restored)])


if __name__ == "__main__":
    with TemporaryDirectory() as directory:
        tracemalloc.start()
        report = measure(Path(directory) / "demo.db")
        report["python_peak_bytes"] = tracemalloc.get_traced_memory()[1]
        tracemalloc.stop()
        print(json.dumps(report, indent=2))
