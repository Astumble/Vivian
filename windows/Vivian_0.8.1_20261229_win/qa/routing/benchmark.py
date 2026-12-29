"""Reproducible geometry comparison, independent of user relevance or the holdout set."""
import json
from statistics import mean, median, quantiles
from time import perf_counter_ns
import tracemalloc

import numpy as np
from . import AxisTree, exact, _order

SEED = 21
DIM = 32


def corpus(n):
    rng = np.random.default_rng(SEED)
    centers = rng.normal(size=(8, DIM))
    points = centers[np.arange(n) % 8] + .45 * rng.normal(size=(n, DIM))
    order = _order(points)
    left, right = order[:n//2], order[n//2:]
    queries = []
    for i in range(12):
        queries.append(("ordinary", points[i]+.2*rng.normal(size=DIM)))
        queries.append(("boundary", (points[left[-1-i]]+points[right[i]])/2))
        # Interpolate representatives of two distinct synthetic topic clusters.
        queries.append(("cross", (centers[i%8]+centers[(i+3)%8])/2 + .1*rng.normal(size=DIM)))
    return points, queries


def timed(fn, *args):
    start = perf_counter_ns()
    result = fn(*args)
    return result, (perf_counter_ns()-start)/1e6


def peak(fn, *args):
    tracemalloc.start()
    try:
        fn(*args)
        return tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()


def latency(times):
    return dict(median_ms=median(times), p95_ms=quantiles(times, n=20, method="inclusive")[-1])


def measure(size):
    points, queries = corpus(size)
    gold, elapsed = [], []
    for _, q in queries:
        result, ms = timed(exact, points, q)
        gold.append(result["ids"])
        elapsed.append(ms)
    _, copy_ms = timed(np.copy, points)
    _, append_ms = timed(np.vstack, (points, queries[0][1]))
    baseline = dict(visited=size, recall5=1., build_ms=copy_ms, update_ms=append_ms,
                    peak_bytes=peak(exact, points, queries[0][1]), **latency(elapsed))
    runs = []
    for growth in ("top", "bottom", "hybrid"):
        tree, cold = timed(AxisTree, points, growth)
        _, update = timed(tree.append, queries[0][1])
        memory = peak(AxisTree, points, growth)
        for strategy in ("fixed", "adaptive"):
            for budget in (size//8, size//4, size):
                visits, times, failed = [], [], []
                groups = {"ordinary": [], "boundary": [], "cross": []}
                for i, (group, q) in enumerate(queries):
                    result, ms = timed(tree.search, q, budget, strategy)
                    predicted = result["ids"]
                    visits.append(result["visited"])
                    times.append(ms)
                    groups[group].append(len(set(predicted) & set(gold[i])) / len(gold[i]))
                    if predicted != gold[i]:
                        failed.append(dict(query=i, group=group, exact=gold[i], approx=predicted,
                                           missed=sorted(set(gold[i])-set(predicted))))
                if max(visits) > budget or (budget == size and failed):
                    raise ValueError("ROUTING_INVARIANT")
                runs.append(dict(growth=growth, strategy=strategy, budget=budget,
                    build_ms=cold, update_ms=update, peak_bytes=memory,
                    query_peak_bytes=peak(tree.search, queries[0][1], budget, strategy),
                    visited=mean(visits), max_visited=max(visits),
                    recall5=mean(v for values in groups.values() for v in values),
                    groups={k: mean(v) for k, v in groups.items()}, failures=failed, **latency(times)))
    return dict(size=size, dimension=DIM, seed=SEED, dataset="clusters-v1", queries=len(queries),
                leaf_size=16, exact=baseline, runs=runs, external_cost=0)


if __name__ == "__main__":
    print(json.dumps([measure(n) for n in (128, 512, 2048)], indent=2))
