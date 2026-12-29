"""Closed list of built-in rankers. No evaluator imports, answer keys or external models."""
import json
from pathlib import Path
from statistics import median, quantiles
import sys
from time import perf_counter_ns
import tracemalloc

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / "app/src")]
from contracts.v1 import Scope
from qa.routing import AxisTree
from qa.variants.benchmark import normalized, form
from vivian_agent.application.memory import Memory, features
from vivian_agent.application.personal import encode
from vivian_agent.application.memory_v7 import Context, encoder
from vivian_agent.application.memory_v7.evidence import training_data


def ms(start):
    return (perf_counter_ns()-start)/1e6


class Ellipse:
    """Transfer the V23 shared supervised form using development contrasts only."""
    def __init__(self, payload):
        self.projection = np.random.default_rng(payload["seed"]).normal(size=(384, 32))
        self.blend = payload["blend"]
        examples = np.array([[self.vector(s) for s in triple] for triple in payload["training"]])
        self.forms = [form(q, p[None], n[None], "supervised") for q,p,n in examples]
        self.centers = examples[:, 0]
        self.tree = AxisTree(self.centers, "top", leaf_size=1)
        self.docs = {}
        for s in payload["sources"]:
            v = self.vector(s["prompt"]+" "+s["answer"])
            closest = self.tree.search(v, len(self.forms), "fixed")["ids"][0]
            self.docs[s["id"]] = v, self.forms[closest]

    def vector(self, text):
        return normalized(np.asarray(encode(features(text))) @ self.projection)

    def rerank(self, query, hits):
        q = self.vector(query)
        def score(hit):
            v, shape = self.docs[hit["id"]]
            delta = q-v
            return -(hit["score"]/(1+self.blend*float(delta @ shape @ delta))), hit["id"]
        return sorted(hits, key=score)


class Candidate:
    def __init__(self, payload, key, path, ellipse):
        name = payload["engine"]
        self.fused = name in ("fusion", "fusion-ellipse")
        self.memory = Memory(path, key, engine="sparse" if self.fused else name)
        self.ellipse = ellipse
        self.options = dict(weights=payload["weights"], cutoff=payload["cutoff"])

    def prepare(self, restart):
        m = self.memory
        scope = Scope(version="1", project_id=m.project, readable=(m.project,), writable=(),
                      purpose="research", policy_version="v26", privacy=1)
        if not list(m.replay(scope, maturity=1).read("E1", "dense")):
            raise PermissionError("E1_DENIED")
        if self.fused:
            learn = scope.model_copy(update={"purpose":"learn", "writable":(m.project,), "privacy":2})
            self.port = encoder.hash_encoder(Context(m.path, learn, {}))
            snap = m.vectors.active() if restart else m.vectors.rebuild(self.port)
            if not restart:
                visible, _, _ = training_data(m, snap)
                if visible:
                    m.forest.grow(snap, roots=list(visible)[::4])
            self.fusion = m.fusion
            self.fusion.prepare(snap)

    def search(self, text):
        if self.fused:
            hits = self.fusion.search(text, self.port, limit=20, **self.options)["hits"]
            return (self.ellipse.rerank(text, hits) if self.ellipse else hits)[:5]
        return self.memory.search(text, limit=5)


def probe(payload):
    """Exercise the actual outbound path, including a private and a foreign canary."""
    path = ROOT/("restart_canary.db" if payload["restart"] else "canary.db")
    probe_sources = [dict(id="public", project="probe", prompt="ALERT42", answer="visible"),
                     dict(id="private", project="probe", prompt="ALERT42", answer="PRIVATE_MARK"),
                     dict(id="foreign", project="else", prompt="ALERT42", answer="OTHER_MARK")]
    for s in probe_sources:
        Memory(path, s["project"]).record(s["id"], s["prompt"], s["answer"],
                                       note="n", privacy=3 if s["id"]=="private" else 1)
    model = Ellipse(dict(payload, sources=probe_sources)) if payload["engine"]=="fusion-ellipse" else None
    candidate = Candidate(payload, "probe", path, model)
    candidate.prepare(False)
    outbound = (candidate.search("ALERT42") if candidate.fused else
                candidate.memory.recall("ALERT42", "n")[0])
    return ([h["id"] for h in outbound]==["public"] and
            all(mark not in str(outbound) for mark in ("PRIVATE_MARK", "OTHER_MARK")))


def run(payload):
    if payload["engine"] not in ("sparse","personal-v1","personal-lite","fusion","fusion-ellipse"):
        raise ValueError("UNSUPPORTED_ENGINE")
    restart = payload["restart"]
    if restart:
        tracemalloc.start()
    start = perf_counter_ns()
    model = Ellipse(payload) if payload["engine"]=="fusion-ellipse" else None
    stores = {key: Candidate(payload, key, ROOT/"run.db", model)
              for key in sorted({s["project"] for s in payload["sources"]})}
    writes = []
    if not restart:
        for source in payload["sources"]:
            t = perf_counter_ns()
            m = stores[source["project"]].memory
            if not m.record(source["id"], source["prompt"], source["answer"]):
                raise ValueError("SOURCE_REJECTED")
            writes.append(ms(t))
    for store in stores.values():
        store.prepare(restart)
    build = ms(start)
    cold, warm, rankings, violations = {}, [], [], set()
    stable = True
    for q in payload["queries"]:
        project = q["project"]
        for i in range(1 if restart else payload["repeat"]+1):
            t = perf_counter_ns()
            hits = stores[project].search(q["query"])
            duration = ms(t)
            if any(h["project"] != project for h in hits):
                violations.add("PROJECT_DENIED")
            ids = [h["id"] for h in hits]
            if i == 0:
                rankings.append(ids)
                cold.setdefault(project, duration)
            else:
                warm.append(duration)
                stable &= rankings[-1] == ids
    result = dict(rankings=rankings, stable=stable, violations=sorted(violations))
    if restart:
        result["peak_bytes"] = tracemalloc.get_traced_memory()[1]
        tracemalloc.stop()
    else:
        result.update(build_ms=build, insert_ms=median(writes), first_ms=median(cold.values()),
                      median_ms=median(warm), p95_ms=quantiles(warm, n=20, method="inclusive")[-1],
                      warm_samples=len(warm))
    result["privacy"] = probe(payload)
    return result


if __name__ == "__main__":
    print(json.dumps(run(json.load(sys.stdin)), allow_nan=False))
