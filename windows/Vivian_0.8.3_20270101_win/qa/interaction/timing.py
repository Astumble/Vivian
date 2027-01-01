"""Summarize real monotonic logs without extrapolating an unfinished soak."""

import argparse
import json
from pathlib import Path
import math
import statistics

ROOT = Path(__file__).resolve().parents[2]
REPORTS = ROOT / "reports/interaction"
LIMITS = {"start_ms": 200, "stop_ms": 300, "clock_diff_ms": 100, "tail_ms": 100}


def describe(values, limit=None):
    seq = sorted(v for v in values if v is not None)
    if not seq:
        return {}
    return dict(
        n=len(seq),
        p50=round(statistics.median(seq), 3),
        p95=round(seq[math.ceil(0.95 * len(seq)) - 1], 3),
        maximum=round(seq[-1], 3),
        over=sum(v > limit for v in seq) if limit else None,
    )


def summarize(path):
    records = [json.loads(line) for line in path.read_text(encoding="utf8").splitlines() if line.strip()]
    first, last = records[0], records[-1]
    assert first["event"] == "start"
    samples = [row for row in records if row["event"] == "cycle"]
    failures = [row for row in records if row["event"] == "failure"]
    interval = max((b["elapsed"] - a["elapsed"] for a, b in zip(records, records[1:])), default=0)
    times = {
        key: describe((r.get(key) for r in samples), limit)
        for key, limit in LIMITS.items()
        if samples and key in samples[0]
    }
    resources = {}
    for name in ("working_mb", "private_mb", "handles", "cpu", "threads"):
        seq = [r[name] for r in records if name in r]
        if seq:
            resources[name] = dict(initial=seq[0], maximum=max(seq), end=seq[-1])
    completed = last["event"] == "end" and last["elapsed"] >= 3600
    verified = (
        completed
        and not failures
        and last["cycles"] == len(samples) > 0
        and last["failures"] == 0
        and all(r["cycle"] == i for i, r in enumerate(samples, 1))
        and all(times.get(k) for k in ("start_ms", "stop_ms", "clock_diff_ms"))
        and not any(v["over"] for v in times.values())
    )
    return dict(
        source=path.name,
        start=first["at"],
        last=last["at"],
        duration=last["elapsed"],
        complete=completed,
        passed=verified,
        cycles=len(samples),
        failures=failures,
        largest_gap=round(interval, 3),
        times=times,
        resources=resources,
        loaded=first["files"],
    )


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("logs", nargs="+", type=Path)
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    summary = [summarize(path) for path in args.logs]
    for row in summary:
        print(json.dumps({k: v for k, v in row.items() if k != "loaded"}, ensure_ascii=False))
    if args.out:
        target = args.out.resolve()
        if not target.is_relative_to(REPORTS.resolve()) or target.suffix != ".json":
            raise ValueError("请将结果写入 reports/interaction 下的 JSON 文件")
        target.write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf8")
    return 0 if all(row["passed"] for row in summary) else 1


if __name__ == "__main__":
    raise SystemExit(main())
