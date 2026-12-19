"""Compare the previous and current note listing on the same disposable data."""
import argparse
import json
import math
from pathlib import Path
import statistics
import sys
import time


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("source", type=Path)
    parser.add_argument("workspace", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    sys.path.insert(0, str(args.source.resolve()))
    from vivian_agent.workbench.notes import NoteStore
    store = NoteStore(args.workspace.resolve() / ".fusion-workbench")
    count = len(store.list_notes())
    samples = []
    for _ in range(30):
        start = time.perf_counter_ns()
        assert len(store.list_notes()) == count
        samples.append((time.perf_counter_ns()-start)/1e6)
    args.output.write_text(json.dumps(dict(notes=count, samples_ms=samples,
        median_ms=statistics.median(samples), p95_ms=sorted(samples)[math.ceil(len(samples)*.95)-1],
        max_ms=max(samples)), indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
