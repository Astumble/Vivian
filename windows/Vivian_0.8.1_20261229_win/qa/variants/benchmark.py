"""Synthetic ablations. Routing, branch budget, inputs and test targets stay fixed."""
from pathlib import Path
from statistics import median, quantiles
from time import perf_counter_ns
import json
import sys

import numpy as np

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "app/src"))
from qa.routing import AxisTree
from vivian_agent.application.memory_v7.metric import fit_local


def elapsed(start):
    return (perf_counter_ns() - start) / 1e6


def normalized(x):
    return x / np.maximum(1e-12, np.linalg.norm(x, axis=-1, keepdims=True))


def corpus(seed, size, count):
    rng = np.random.default_rng(seed)
    latent = normalized(rng.normal(size=(size, 5)))
    rotation = np.linalg.qr(rng.normal(size=(8, 8)))[0]

    def observe(items):
        noise = rng.normal(size=(len(items), 3))
        return normalized(np.column_stack((items + rng.normal(0, .045, items.shape), .24*noise)) @ rotation)

    docs = observe(latent)
    support = observe(latent)
    targets = rng.choice(size, count*2, replace=False)
    queries = observe(latent[targets])
    # Synthetic training graph, independent of the query IDs and evaluation rankings.
    order = np.argsort(-latent @ latent.T, axis=1, kind="stable")
    return docs, support, order[:, 1:7], order[:, -3:], queries, targets


def branches(root):
    if not root.children:
        yield root
    for child in root.children:
        yield from branches(child)


def pools(docs, queries, budget):
    start = perf_counter_ns()
    tree = AxisTree(docs, "top", leaf_size=8)
    leaves = list(branches(tree.root))
    build = elapsed(start)
    groups, costs = [], []
    for q in queries:
        start = perf_counter_ns()
        ordered = sorted(leaves, key=lambda leaf: np.linalg.norm(leaf.center - q))
        groups.append(np.concatenate([leaf.ids for leaf in ordered])[:budget])
        costs.append(elapsed(start))
    return np.asarray(groups), build, costs


def transform(name, seed, docs, pos, neg):
    if name == "graph":
        anchors = normalized(np.random.default_rng(seed+1).normal(size=docs.shape))
        coords = normalized(anchors + anchors[pos].mean(axis=1) - .25*anchors[neg].mean(axis=1))
        def project(q, pool):
            # Place a new query on the random graph using only the common candidate set.
            similarity = docs[pool] @ q
            top = np.argsort(-similarity, kind="stable")[:4]
            weights = np.exp(8*(similarity[top]-similarity[top].max()))
            return normalized(weights @ coords[pool[top]])
        return coords, project

    deltas = (docs[:, None, :] - docs[pos]).reshape(-1, docs.shape[1])
    values, axes = np.linalg.eigh(deltas.T @ deltas / len(deltas))
    matrix = axes / np.sqrt(values + .015)
    def project(q, pool):
        z = normalized(q @ matrix)
        if name == "single":
            return z
        return np.concatenate((q, z), axis=-1) / np.sqrt(2.)
    return project(docs, None), project


def metrics(rows, truth, groups, ids, reference, times, build):
    failures = []
    hit1 = hit3 = 0
    for i, (ranked, target) in enumerate(zip(rows, truth, strict=True)):
        target = int(target)
        rank = ranked.index(target)+1 if target in ranked else None
        old = reference[i]
        prior = old.index(target)+1 if target in old else None
        hit1 += rank == 1
        hit3 += rank is not None and rank <= 3
        if rank != 1:
            failures.append(dict(id=ids[i], rank=rank, baseline_rank=prior,
                                 cause="routing_miss" if target not in groups[i] else
                                 "below_first" if rank else "outside_top5"))
    return dict(hit1=hit1, hit3=hit3, ranking=rows, budget=len(groups[0]), failures=failures,
                build_ms=build, median_ms=median(times), p95_ms=quantiles(times, n=20, method="inclusive")[-1])


def form(center, positives, negatives, direction):
    """Small experimental matrices only. The production metric remains low rank."""
    dims = len(center)
    if direction != "supervised":
        local = fit_local(center, [(p, 1.) for p in positives], [], rank=4)
        statistical = local.residual * np.eye(dims) + (local.axes.T * local.weights) @ local.axes
        statistical *= dims / np.trace(statistical)
        if direction == "statistical":
            return statistical
    # A discriminative direction comes from the positive part of the between-class contrast.
    plus, minus = positives-center, negatives-center
    contrast = minus.T @ minus / len(minus) - plus.T @ plus / len(plus)
    values, axes = np.linalg.eigh(contrast)
    supervised = .05*np.eye(dims) + (axes[:, -4:]*np.maximum(values[-4:], 0)) @ axes[:, -4:].T
    supervised *= dims / np.trace(supervised)
    return supervised if direction == "supervised" else .5*(statistical + supervised)


def ablate(geometry, direction, model, support, pos, neg, queries, pools_, truth, ids, reference):
    coords, project = model
    start = perf_counter_ns()
    knowledge = np.stack([form(v, coords[pos[i]], coords[neg[i]], direction)
                          for i, v in enumerate(coords)])
    query_forms = None
    if geometry == "separate":
        query_forms = np.stack([form(v, support[pos[i]], support[neg[i]], direction)
                                for i, v in enumerate(support)])
    build = elapsed(start)
    ranks, times = [], []
    for q, pool in zip(queries, pools_, strict=True):
        start = perf_counter_ns()
        point = project(q, pool)
        delta = coords[pool] - point
        metric = knowledge[pool]
        if geometry != "shared":
            # Match an unseen query to a training prototype using only the common candidate IDs.
            near = pool[np.argsort(-(support[pool] @ point), kind="stable")]
            prototype = near[0]
            if geometry == "separate":
                query_metric = query_forms[prototype]
            else:
                # Temporary positives are local proxies. Negative labels come from the training graph.
                query_metric = form(point, support[near[:6]], support[neg[prototype]], direction)
            metric = .5*(metric + query_metric)
        distances = np.einsum("ni,nij,nj->n", delta, metric, delta)
        if not np.all(np.isfinite(distances)) or np.any(distances < -1e-10):
            raise ValueError("INVALID_DISTANCE")
        ranks.append(pool[np.argsort(distances, kind="stable")[:5]].tolist())
        times.append(elapsed(start))
    row = metrics(ranks, truth, pools_, ids, reference, times, build)
    row.update(queries=len(queries), model_bytes=knowledge.nbytes + (
        query_forms.nbytes if query_forms is not None else 0))
    return row


def compare(seed=23, size=256, budget=64, count=64, *, spaces_only=False):
    if not 5 <= budget <= size or not 2 <= count <= size//2 or size < 16:
        raise ValueError("INVALID_SAMPLE")
    docs, support, pos, neg, queries, targets = corpus(seed, size, count)
    groups, tree_ms, routing = pools(docs, queries, budget)
    selection = [f"S{i}" for i in range(count)]
    evaluation = [f"T{i}" for i in range(count)]
    reference = [pool[np.argsort(-(docs[pool] @ q), kind="stable")[:5]].tolist()
                 for pool, q in zip(groups, queries)]
    spaces, scores, models = {}, {}, {}
    for name in ("dual", "graph", "single"):
        start = perf_counter_ns()
        coords, project = transform(name, seed, docs, pos, neg)
        build = elapsed(start)
        models[name] = coords, project
        ranks, times = [], []
        for pool, q in zip(groups, queries):
            start = perf_counter_ns()
            point = project(q, pool)
            ranks.append(pool[np.argsort(-(coords[pool] @ point), kind="stable")[:5]].tolist())
            times.append(elapsed(start))
        valid = metrics(ranks[:count], targets[:count], groups[:count], selection, reference, times[:count], build)
        scores[name] = (valid["hit1"], valid["hit3"])
        spaces[name] = metrics(ranks[count:], targets[count:], groups[count:], evaluation,
                               reference[count:], times[count:], build)
    winner = max(scores, key=scores.get)
    report = dict(dataset="synthetic-variants-v1", seed=seed, size=size, input_dimension=docs.shape[1],
                  budget=budget, selection_ids=selection, evaluation_ids=evaluation,
                  candidate_pool=groups[count:].tolist(), evaluation_targets=targets[count:].tolist(),
                  reference=reference[count:], tree_ms=tree_ms, routing_median_ms=median(routing[count:]),
                  spaces=spaces, selection=scores, winner=winner, external_cost=0)
    if not spaces_only:
        model = models[winner]
        start = perf_counter_ns()
        support_groups, _, _ = pools(docs, support, budget)
        prototypes = np.stack([model[1](q, pool) for q, pool in zip(support, support_groups)])
        report["prototype_ms"] = elapsed(start)
        report["ellipsoids"] = {}
        for geometry in ("shared", "separate", "temporary"):
            table = {}
            for direction in ("statistical", "supervised", "hybrid"):
                row = ablate(geometry, direction, model, prototypes, pos, neg, queries[count:],
                             groups[count:], targets[count:], evaluation, spaces[winner]["ranking"])
                table[direction] = dict(row, space=winner)
            report["ellipsoids"][geometry] = table
    return report


if __name__ == "__main__":
    print(json.dumps(compare(), indent=2))
