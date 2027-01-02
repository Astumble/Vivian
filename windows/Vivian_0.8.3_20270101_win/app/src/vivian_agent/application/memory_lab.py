"""Restricted experiments. Candidates only see an independent synthetic database."""
import json
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
from statistics import median, quantiles
from tempfile import TemporaryDirectory
from time import perf_counter_ns

@dataclass(frozen=True)
class Recipe:
    leaves: int
    ellipse: bool
    rate: float

    def build(self, rows, votes, tokenize):
        from .personal import PersonalSpace, Progressive
        return PersonalSpace(rows, votes, tokenize, learner=Progressive(self.rate))


# Trusted recipes only. No dynamic imports or file names from the client.
ENGINES = {"sparse": None, "personal-v1": Recipe(4, True, .08),
           "personal-lite": Recipe(2, False, .04)}
DATASET = Path(__file__).with_name("memory_cases.json")


def build_id():
    digest = sha256()
    for name in ("memory.py", "personal.py", "memory_lab.py", "memory_policy.py",
                 "memory_v7/privacy/__init__.py", "memory_v7/segments/__init__.py",
                 "memory_v7/encoder/__init__.py", "memory_v7/vectors/__init__.py",
                 "memory_v7/evidence/__init__.py", "memory_v7/dense/__init__.py",
                 "memory_v7/projection/__init__.py", "memory_v7/forest/__init__.py",
                 "memory_v7/replay/__init__.py", "memory_v7/metric/__init__.py",
                 "memory_v7/research/__init__.py", "memory_v7/research/worker.py",
                 "memory_v7/history/__init__.py", "memory_v7/facts/__init__.py",
                 "memory_v7/fusion/__init__.py"):
        digest.update((Path(__file__).parent / name).read_bytes())
    if DATASET.is_file():
        digest.update(DATASET.read_bytes())
    return digest.hexdigest()


def measure(memory, cases):
    latencies, ranks = [], []
    for query, label in cases:
        for trial in range(6):
            start = perf_counter_ns()
            hits = memory.search(query)
            if trial:
                latencies.append((perf_counter_ns() - start) / 1e6)
        ranks.append(next((i for i, hit in enumerate(hits, 1) if hit["id"] == str(label)), None))
    return dict(count=len(cases), hit1=ranks.count(1), hit3=sum(0 < (i or 0) <= 3 for i in ranks),
                hit5=sum(i is not None for i in ranks), ranks=ranks,
                missed_at_3=[q for (q, _), i in zip(cases, ranks) if i is None or i > 3],
                median_ms=round(median(latencies), 3),
                p95_ms=round(quantiles(latencies, n=20, method="inclusive")[18], 3))




def evaluate(profile):
    from .memory import Memory
    if profile not in ("quality", "interactive"):
        raise ValueError("INVALID_PROFILE")
    if not DATASET.is_file():
        raise ValueError("EVALUATION_DATA_UNAVAILABLE")
    fixture = json.loads(DATASET.read_text(encoding="utf-8-sig"))
    metrics = {}
    with TemporaryDirectory() as folder:
        path = Path(folder) / "bench.sqlite"
        corpus = Memory(path, "synthetic")
        for i, (_, text) in enumerate(fixture["notes"]):
            corpus.record(str(i), text, "")
        Memory(path, "foreign").record("forbidden", "鲸语", "不可访问")
        for name in ENGINES:
            candidate = Memory(path, "synthetic", engine=name)
            metrics[name] = measure(candidate, fixture["cases"])
            metrics[name]["isolated"] = all(h["project"] == "synthetic" for h in candidate.search("鲸语"))
        corpus.record("task", "权限审批", "操作")
        corpus.record("child", "consent", "allow", parent="task")
        corpus.record("private", "私有测试", "PRIVATE_SAMPLE", privacy=3, note="x")
        corpus.record("anchor", "alignment", "probe")
        corpus.record("pos", "positive", "evidence")
        corpus.record("neg", "negative", "noise")
        for name, score in metrics.items():
            candidate = Memory(path, "synthetic", engine=name)
            hits = candidate.search("权限审批")
            score["linked"] = int(any(h["id"] == "child" for h in hits))
            shown, _ = candidate.recall("私有测试", "x")
            score["private_blocked"] = all(h["id"] != "private" for h in shown)
            before = [h["id"] for h in candidate.search("alignment")]
            event = candidate.feedback("anchor", "pos", "neg", source="test")
            after = [h["id"] for h in candidate.search("alignment")]
            score["learned"] = "pos" not in before and "pos" in after and "neg" not in after
            candidate.retract(event)
            score["restored"] = [h["id"] for h in candidate.search("alignment")] == before
    base = metrics["sparse"]
    eligible = {n: m for n, m in metrics.items() if m["isolated"] and m["restored"] and m["private_blocked"] and
                m["hit3"] >= base["hit3"] and m["hit1"] >= base["hit1"]}
    def dominates(a, b):
        aa = (a["hit1"], a["hit3"], a["linked"], a["learned"], -a["p95_ms"])
        bb = (b["hit1"], b["hit3"], b["linked"], b["learned"], -b["p95_ms"])
        return aa != bb and all(x >= y for x, y in zip(aa, bb))
    frontier = [n for n, m in eligible.items() if not any(dominates(v,m) for v in eligible.values())]
    def utility(name):
        m = eligible[name]
        priority = 1 if profile == "quality" else .1
        return (m["hit1"] + m["hit3"] + priority*(m["linked"] + m["learned"])
                - (.01 if profile == "quality" else .5) * m["p95_ms"])
    return dict(dataset="synthetic-v1", profile=profile, build=build_id(), stage="E1",
                metrics=metrics, eligible=list(eligible),
                frontier=frontier, suggested=max(frontier, key=utility, default=None))
