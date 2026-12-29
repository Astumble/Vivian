"""Run from the project root via python -B -X utf8 -m qa.benchmarks.evaluation."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
from statistics import median, quantiles
import sys
from tempfile import TemporaryDirectory
from time import perf_counter_ns
import tracemalloc

from qa.retrieval.corpus import HERE, LEGACY, load_gold, load_inputs

ROOT = HERE.parents[1]
if __name__ == "__main__":
    sys.path.insert(0, str(ROOT / "app/src"))
from vivian_agent.application.memory import Memory
from vivian_agent.application.memory_lab import build_id

ENGINES = ("sparse", "personal-v1", "personal-lite")
K = 5
REPEATS = 5


def frozen_plan():
    manifest = json.loads((HERE / "manifest.json").read_bytes())
    return dict(build=build_id(), evaluator=sha256(Path(__file__).read_bytes()).hexdigest(),
                loader=sha256((HERE / "corpus.py").read_bytes()).hexdigest(),
                dependencies=sha256((ROOT / "requirements/requirements.lock").read_bytes()).hexdigest(),
                data=manifest, engines=list(ENGINES), k=K, warm_iterations=REPEATS,
                seed=42, input_dimension=384, projection_dimension=128, model="hash384-v1",
                metrics=["hit1", "hit3", "false_rate", "warm_p95_ms", "python_peak_bytes"],
                acceptance="report_only", max_scope_violations=0, cost_micro_cny=0)


def _rank(items, target):
    return items.index(target) + 1 if target in items else None


def score(labels, responses, baseline=None):
    if labels.keys() != responses.keys():
        raise ValueError("INCOMPLETE_RUN")
    hit1 = hit3 = empty = false = 0
    failures = []
    for key, target in labels.items():
        items = responses[key]
        rank = _rank(items, target)
        if target is None:
            empty += 1
            false += bool(items)
            if not items:
                continue
            cause = "false_recall"
        else:
            hit1 += rank == 1
            hit3 += rank is not None and rank <= 3
            if rank == 1:
                continue
            cause = "below_first" if rank else "outside_top5" if items else "no_candidate"
        failures.append(dict(id=key, rank=rank, baseline_rank=_rank((baseline or responses)[key], target),
                             cause=cause, returned=len(items)))
    return dict(answered=len(labels)-empty, hit1=hit1, hit3=hit3, no_answer=empty,
                false_recalls=false, false_rate=false/empty if empty else None, failures=failures)


def _ms(start):
    return (perf_counter_ns() - start) / 1e6


def _run(engine, sources, questions):
    with TemporaryDirectory() as temp:
        path = Path(temp) / "eval.sqlite"
        start = perf_counter_ns()
        stores = {p: Memory(path, p, engine=engine) for p in sorted({s.project for s in sources})}
        writes = []
        for s in sources:
            t = perf_counter_ns()
            if not stores[s.project].record(s.id, s.prompt, s.answer):
                raise ValueError("SOURCE_EXCLUDED")
            writes.append(_ms(t))
        build = _ms(start)
        cold, warm, responses = {}, [], {}
        for q in questions:
            store = stores[q.project]
            request = q.request()
            for iteration in range(REPEATS + 1):
                t = perf_counter_ns()
                hits = store.search(**request, limit=K)
                duration = _ms(t)
                if any(h["project"] != q.project for h in hits):
                    raise PermissionError("PROJECT_DENIED")
                if q.project not in cold:
                    cold[q.project] = duration
                elif iteration > 0:
                    warm.append(duration)
                ids = [h["id"] for h in hits]
                if responses.setdefault(q.id, ids) != ids:
                    raise ValueError("UNSTABLE_RESULTS")
        return responses, dict(build_ms=build, insert_median_ms=median(writes),
                               first_query_ms=median(cold.values()), cold_projects=len(cold),
                               warm_median_ms=median(warm), warm_p95_ms=quantiles(
                                   warm, n=20, method="inclusive")[18], warm_samples=len(warm))


def evaluate(split, *, plan=None):
    if split == "holdout" and plan != frozen_plan():
        raise ValueError("FROZEN_PLAN_REQUIRED")
    if split not in ("legacy", "dev", "holdout"):
        raise ValueError("UNKNOWN_SPLIT")
    for name, digest in frozen_plan()["data"]["sha256"].items():
        if name == "memory_cases.json" or name.startswith(f"qa/retrieval/{split}."):
            source = LEGACY if name == "memory_cases.json" else ROOT / name
            if sha256(source.read_bytes()).hexdigest() != digest:
                raise ValueError("DATA_CHANGED")
    sources, questions = load_inputs(split)
    runs = {}
    for name in ENGINES:
        responses, metrics = _run(name, sources, questions)
        # Keep allocation tracing overhead out of wall-clock measurements.
        tracemalloc.start()
        try:
            replay, _ = _run(name, sources, questions)
            metrics["python_peak_bytes"] = tracemalloc.get_traced_memory()[1]
        finally:
            tracemalloc.stop()
        if replay != responses:
            raise ValueError("UNSTABLE_RESULTS")
        runs[name] = responses, metrics
    # Only the evaluator reads labels after every engine has produced its rankings.
    gold = load_gold(split)
    labels = {key: item.source_id for key, item in gold.items()}
    for responses, metrics in runs.values():
        metrics.update(score(labels, responses, runs["sparse"][0]))
        for failure in metrics["failures"]:
            failure["group"] = gold[failure["id"]].group
    return {name: metrics for name, (_, metrics) in runs.items()}


def main():
    parser = argparse.ArgumentParser()
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--freeze", type=Path)
    mode.add_argument("--holdout", type=Path)
    args = parser.parse_args()
    if args.freeze:
        with args.freeze.open("x", encoding="utf8") as fp:
            json.dump(frozen_plan(), fp, indent=2)
        return
    if args.holdout:
        frozen = json.loads(args.holdout.read_bytes())
        result = dict(plan=frozen, holdout=evaluate("holdout", plan=frozen))
    else:
        from qa.benchmarks.space_bench import measure
        result = dict(plan=frozen_plan(), pretrained="not_measured", holdout="not_measured")
        for split in ("legacy", "dev"):
            try:
                result[split] = evaluate(split)
            except FileNotFoundError:
                result[split] = "not_measured"
        result["geometry"] = measure(512)
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
