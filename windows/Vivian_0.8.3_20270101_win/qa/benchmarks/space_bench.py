"""Measure principal-axis routing quality separately from end-user relevance."""
import json
from pathlib import Path
from statistics import mean
import sys
from tempfile import TemporaryDirectory
from time import perf_counter

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / "app/src")]
from vivian_agent.application.memory import Memory


def measure(size):
    with TemporaryDirectory() as folder:
        m = Memory(Path(folder) / "memory.sqlite", "synthetic", engine="personal-v1")
        for i in range(size):
            m.record(str(i), f"module{i % 17} case{i} renderer{i % 31}", f"topic{i % 11} error{i % 23}")
        start = perf_counter()
        m.probe("warmup")
        build = perf_counter() - start
        runs = []
        for leaves in (1, 2, 4, 8, 16):
            results = [m.probe(f"module{i%17} case{i} topic{i%11}", leaves=leaves)
                       for i in range(0, size, size//32)]
            runs.append(dict(leaves=leaves,
                    mean_visited=mean(r["visited"] for r in results),
                    mean_recall5=round(mean(r["recall"] for r in results), 4),
                    top1_agreement=sum(r["approx"][0]==r["exact"][0] for r in results),
                    levels=max(r["levels"] for r in results)))
            if runs[-1]["mean_visited"] == size:
                break
        return dict(nodes=size, queries=len(results), cold_seconds=round(build, 3), runs=runs)


if __name__ == "__main__":
    print(json.dumps([measure(n) for n in (128,512)], indent=2))
