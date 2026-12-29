"""Development-only calibration. The candidate never receives fixture labels or metadata."""
from itertools import product
from pathlib import Path
from tempfile import TemporaryDirectory
import json
import sys
from time import perf_counter
from statistics import median, quantiles

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "app/src"))

from contracts.v1 import Scope
from qa.benchmarks.evaluation import score, frozen_plan
from qa.retrieval.corpus import load_inputs, load_gold
from vivian_agent.application.memory import Memory
from vivian_agent.application.memory_v7 import Context, encoder
from vivian_agent.application.memory_v7.fusion import DEFAULT, rank


def context(m):
    scope = Scope(version="1", project_id=m.project, readable=(m.project,), writable=(m.project,),
                  purpose="learn", policy_version="dev-only", privacy=2)
    return Context(m.path, scope, {})


def calibrate(split="dev"):
    if split != "dev":
        raise ValueError("DEV_ONLY")
    sources, questions = load_inputs("dev")
    baseline, candidates, times = {}, {}, []
    with TemporaryDirectory() as folder:
        path = Path(folder)/"calibration.db"
        stores = {p: Memory(path, p) for p in sorted({s.project for s in sources})}
        for s in sources:
            stores[s.project].record(s.id, s.prompt, s.answer)
        sessions = {}
        for p, m in stores.items():
            port = encoder.hash_encoder(context(m))
            snap = m.vectors.rebuild(port)
            roots = [v.source_id for v in m.vectors.read(snap)][::4]
            m.forest.grow(snap, roots=roots)
            f = m.fusion
            f.prepare(snap)
            sessions[p] = (f, port)
        for q in questions:
            baseline[q.id] = [h["id"] for h in stores[q.project].search(q.query)]
            f, port = sessions[q.project]
            start = perf_counter()
            hits = f.search(q.query, port, limit=20)["hits"]
            times.append(1000*(perf_counter()-start))
            if any(h["project"] != q.project for h in hits):
                raise PermissionError("PROJECT_DENIED")
            candidates[q.id] = hits
    labels = {key: value.source_id for key, value in load_gold("dev").items()}
    def evaluate(weights, cutoff):
        rankings = {key: [h["id"] for h in rank(hits, weights, 5, cutoff)]
                    for key, hits in candidates.items()}
        return score(labels, rankings, baseline)

    grid = []
    for dense, personal, tree, cutoff in product((.7, .25, 1.), (.3, .1), (.2, .05), (0., .08, .15, .25)):
        weights = dict(DEFAULT, dense=dense, personal=personal, tree=tree)
        metrics = evaluate(weights, cutoff)
        quality = (metrics["hit1"] + metrics["hit3"] - 2*metrics["false_recalls"], metrics["hit1"])
        grid.append((quality, weights, cutoff, metrics))
    _, weights, cutoff, metrics = max(grid, key=lambda r: r[0])
    return dict(split=split, model="hash384-v1", configurations=len(grid),
                weights=weights, cutoff=cutoff, sparse=score(labels, baseline),
                default=evaluate(DEFAULT, 0.), fitted=metrics,
                median_ms=median(times), p95_ms=quantiles(times, n=20, method="inclusive")[-1])


def examples():
    """Explicit fixed vectors demonstrate wiring only. No retrieval labels are used."""
    from dataclasses import replace
    with TemporaryDirectory() as folder:
        m = Memory(Path(folder)/"examples.sqlite", "demo")
        def encode(text):
            if "光谱" in text:
                return (1, 1, 0, 0)
            if "声音" in text:
                return (0, 1, 0, 0)
            if "首字" in text or "冒字" in text:
                return (1, 0, 0, 0)
            if "端口" in text:
                return (0, 0, 1, 0)
            return (0, 0, 0, 1)
        port = encoder.LocalEncoder(context(m).scope, "fixture", "v1", 4, encode, encode)
        m.record("time", "性能", "首字延迟")
        m.record("sound", "声音", "采样率")
        m.record("cross", "光谱", "混合实验", parent="time")
        m.record("code", "构建", "IDX-204 重试")
        for key, value, day in (("old", "4173", "2025-01-01"), ("new", "8123", "2025-02-01")):
            m.record(key, "端口", value)
            m.facts.put(key, "port", value, since=day, kind="decision", confirmed=True)
        snap = m.vectors.rebuild(port)
        m.forest.grow(snap, roots=["time", "sound"])
        fusion = m.fusion
        fusion.prepare(snap)
        queries = [
            ("exact", "IDX-204", "code", replace(port, fallback_reason="MODEL_MISSING"), {}),
            ("paraphrase", "多久开始冒字", "time", port, {}),
            ("history", "端口", "old", port, dict(fact="port", at="2025-01-15")),
            ("cross", "声音和光谱", "cross", port, {})]
        results = []
        for kind, query, target, backend, options in queries:
            result = fusion.search(query, backend, **options)
            ranked = [h["id"] for h in result["hits"]]
            i = ranked.index(target)
            results.append(dict(kind=kind, query=query, rank=i+1, target=result["hits"][i],
                                degraded=result["degraded"]))
        return results


if __name__ == "__main__":
    print(json.dumps(dict(build=frozen_plan()["build"], calibration=calibrate(),
                          examples=examples()), ensure_ascii=False, indent=2))
