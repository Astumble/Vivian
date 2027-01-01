"""Read isolated controls or stage probes. No device, model or history access."""

import argparse
import json
import math
from pathlib import Path


def percentile(values: list, fraction: float):
    if not values:
        return None
    return round(sorted(values)[math.ceil(len(values) * fraction) - 1], 3)


def stage(records: list) -> dict:
    result = {}
    for role in ("panel", "pet"):
        frames = {}
        for item in records:
            row = item.get("clients", {}).get(role)
            if item.get("seconds") is not None and row and row.get("seen"):
                frames[row["seen"]] = row
        if len(frames) < 2:
            continue
        series = list(frames.values())
        start, end = series[0], series[-1]
        seconds = end["seen"] - start["seen"]
        rates = [r["fps"] for r in series]
        result[role] = dict(
            seconds=round(seconds, 2),
            samples=len(series),
            mean=round((end["frames"] - start["frames"]) / seconds, 3),
            p5=percentile(rates, 0.05),
            minimum=min(rates),
            max_gap=round(max(b - a for a, b in zip(frames, list(frames)[1:])), 3),
            resets=sum(b["frames"] < a["frames"] for a, b in zip(series, series[1:])),
            errors=sum(bool(r["error"]) for r in series),
            hidden=sum(r["visibility"] != "visible" for r in series),
            degraded=sum(bool(r["degraded"]) for r in series),
            spikes=end["spikes"],
            atlases=end["atlases"],
            source=end["source"],
            sizes=sorted(set(str(r["size"]) for r in series)),
            source_size=end.get("sourceSize"),
            viewport=end["viewport"],
            core=end.get("coreFrames", 0) - start.get("coreFrames", 0),
            received=end.get("receivedFrames", 0) - start.get("receivedFrames", 0),
        )
    draws = [x for r in records for x in r.get("draws", [])]
    for name in ("start", "text"):
        events = [r["fired"] for r in records if r.get("cue") == name and r.get("fired")]
        if not events or not draws:
            continue
        delays = []
        for fired in events:
            candidate = next(
                (
                    stamp - fired
                    for stamp, value in draws
                    if fired <= stamp < fired + 1000
                    and (value <= -1 if name == "start" else value >= 1)
                ),
                None,
            )
            delays.append(candidate)
        hot = delays if name == "start" else delays[1:]
        result[name] = dict(
            n=len(events),
            missed=delays.count(None),
            first=delays[0],
            hot_count=len(hot) - hot.count(None),
            hot_p95=percentile([v for v in hot if v is not None], 0.95),
            delays=delays,
        )
    result["policies"] = sorted(
        set(
            (r.get("decision") or {}).get("output", {}).get("id", "")
            for r in records
            if (r.get("decision") or {}).get("output")
        )
    )
    result["completed"] = max((r.get("finished", 0) for r in records), default=0)
    result["max_rss"] = max(r.get("rssMB", 0) for r in records)
    return result


def controls(rows: list) -> dict:
    timings = []
    for src, dst in zip(rows, rows[1:]):
        if src["step"] == "capture" and dst["step"] == "return":
            timings.append((dst["events"]["First"], round(1000 * (dst["elapsed"] - src["elapsed"]))))
    cases = [r for r in rows if r["step"] == "return"]
    return dict(
        dpr=rows[-1].get("dpr"),
        end=rows[-1]["step"],
        n=len(timings),
        cold=timings[0] if timings else None,
        p95_capture=percentile([x[0] for x in timings[1:]], 0.95),
        p95_fill=percentile([x[1] for x in timings[1:]], 0.95),
        overflow=max(r["row"]["overflow"] for r in rows),
        models=sorted({r["model"] for r in cases if r.get("model")}),
    )


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("directories", nargs="+", type=Path)
    args = parser.parse_args()
    results = {}
    for path in args.directories:
        rows = [
            json.loads(x) for x in (path / "observations.jsonl").read_text(encoding="utf8").splitlines()
        ]
        results[path.name] = controls(rows) if path.name.startswith("controls-") else stage(rows)
    print(json.dumps(results, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
