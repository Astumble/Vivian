"""Compare sparse vs locally embedded retrieval on the existing synthetic development set."""
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from time import perf_counter

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "app/src"), str(ROOT / "app")]


def evaluate():
    from vivian_agent.application.memory import Memory
    from vivian_agent.application.memory_lab import measure
    from vivian_agent.application.memory_v7.semantic import LocalBGE, semantic_registry
    from vivian_agent.extensions.agents.vivian import memory_for

    fixture = json.loads((ROOT / "qa/retrieval/memory_cases.json").read_text(encoding="utf-8-sig"))
    model = LocalBGE(ROOT / "models/bge-small-zh-v1.5")
    with TemporaryDirectory() as folder:
        tmp = Path(folder)
        memory = memory_for(tmp / "data", tmp / "workspace", registry=semantic_registry(model))
        start = perf_counter()
        for i, (_, text) in enumerate(fixture["notes"]):
            memory.record(str(i), text, "")
            assert memory.vector_info(str(i)), memory.index_error
        duration = perf_counter() - start
        sparse = Memory(memory.path, memory.project, engine="sparse")
        results = {m.engine: measure(m, fixture["cases"]) for m in (sparse, memory)}
        assert memory.trace["engine"] == "local-bge"
        return dict(model=model.version, dimension=model.dimension, records=len(fixture["notes"]),
                    dataset="memory_cases.json", index_seconds=round(duration, 3), metrics=results)


if __name__ == "__main__":
    print(json.dumps(evaluate(), ensure_ascii=False, indent=2))
