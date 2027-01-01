"""Summarize collected Qt probes. Refuse to certify a short or interrupted run."""

from pathlib import Path
import argparse
import json
import math
import statistics
import sys


def distribution(values):
    if not values:
        return None
    xs = sorted(values)

    def percentile(q):
        return round(xs[max(0, math.ceil(len(xs) * q) - 1)], 3)

    return dict(
        min=percentile(0),
        p05=percentile(0.05),
        median=percentile(0.5),
        p95=percentile(0.95),
        max=percentile(1),
        average=round(statistics.mean(xs), 3),
    )


def render(rows, client):
    series = [(r["seconds"], r["clients"].get(client)) for r in rows]
    live = [(t, c) for t, c in series if c]
    if len(live) < 2:
        return dict(missing=len(rows) - len(live))
    rates = [c["fps"] for _, c in live]
    elapsed = live[-1][0] - live[0][0]
    count = live[-1][1]["frames"] - live[0][1]["frames"]
    gaps = [t - prev for (prev, _), (t, _) in zip(live, live[1:])]
    return dict(
        samples=len(live),
        missing=len(rows) - len(live),
        seconds=round(elapsed, 3),
        frames=count,
        fps=round(count / elapsed, 3),
        sample_fps=distribution(rates),
        below30=sum(n < 30 for n in rates),
        zero=sum(n == 0 for n in rates),
        max_sample_gap=round(max(gaps), 3),
        errors=sum(bool(c["error"]) for _, c in live),
        hidden=sum(c.get("visibility") == "hidden" for _, c in live),
        resets=sum(cur["frames"] < prev["frames"] for (_, prev), (_, cur) in zip(live, live[1:])),
        sources=sorted(set(c.get("source", "unknown") for _, c in live)),
    )


def summary(log):
    rows = [r for r in log if r.get("seconds") is not None]
    calls = [r for r in log if "latency_ms" in r]
    decisions = [r["latency_ms"] for r in calls if r["op"] in ("motion.perform", "emotion.set")]
    if not rows:
        raise ValueError("尚无双端就绪后的样本")
    elapsed = round(log[-1].get("finished", rows[-1]["seconds"]), 3)
    windows = {name: render(rows, name) for name in ("panel", "pet")}
    complete = "finished" in log[-1] and elapsed >= 1800
    continuous = complete and all(
        c.get("seconds", 0) >= 1800
        and not (c["missing"] or c["resets"] or c["errors"] or c["zero"])
        and c["max_sample_gap"] < 5
        for c in windows.values()
    )
    outcomes = [
        dict(
            op=r["op"],
            scene=r["args"].get("scene"),
            action=(r.get("decision") or {}).get("action"),
            suppressed=r["suppressed"],
            sequence=r["seq"],
        )
        for r in calls
    ]
    return dict(
        seconds=elapsed,
        completed=complete,
        continuous=continuous,
        mean_fps_target=continuous and all(c["fps"] >= 30 for c in windows.values()),
        windows=windows,
        samples=len(rows),
        cpu_system_percent=distribution([r["cpu_pct"] for r in rows]),
        working_set_mib=distribution([r["rssMB"] for r in rows]),
        startup_peak_mib=max(r["rssMB"] for r in log if "rssMB" in r),
        last_mib=rows[-1]["rssMB"],
        latency_ms=distribution([r["latency_ms"] for r in calls]),
        calls=len(calls),
        decisions=len(decisions),
        decision_latency_ms=distribution(decisions),
        latency_target=bool(decisions) and max(decisions) < 100,
        outcomes=outcomes,
        versions=sorted(
            {r["decision"]["output"]["id"] for r in calls if (r.get("decision") or {}).get("output")}
        ),
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("folder", type=Path)
    parser.add_argument("--partial", action="store_true")
    opts = parser.parse_args()
    rows = [json.loads(line) for line in (opts.folder / "observations.jsonl").read_text("utf8").splitlines()]
    report = summary(rows)
    print(json.dumps({k: v for k, v in report.items() if k != "outcomes"}, ensure_ascii=False, indent=2))
    if not opts.partial:
        (opts.folder / "metrics.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), "utf8")
        if not report["continuous"]:
            sys.exit(1)
