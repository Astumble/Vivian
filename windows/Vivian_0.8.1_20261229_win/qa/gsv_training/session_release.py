"""Replay the authenticated host, retain an isolated log and summarize per-cycle timings."""

import argparse
import hashlib
import json
from math import ceil
from pathlib import Path
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]
BASE = ROOT / "reports/gsv_training"
sys.path.insert(0, str(ROOT / "qa/interaction"))


def scan(path):
    rows = [json.loads(line) for line in path.read_text(encoding="utf8").splitlines()]
    assert rows[0]["event"] == "start" and rows[-1]["event"] == "end"
    start, end = rows[0], rows[-1]
    good = [r for r in rows if r["event"] == "cycle"]
    bad = [r for r in rows if r["event"] == "failure"]
    assert [r["cycle"] for r in rows[1:-1]] == list(range(1, end["cycles"] + 1))
    assert len(bad) == end["failures"] and len(good) + len(bad) == end["cycles"]
    assert start["sink"] == "Silent" and not start["speaker"]
    changed = []
    current = {
        p.name: hashlib.sha256(p.read_bytes()).hexdigest()
        for p in (ROOT / "app/native_app/interaction").glob("*.py")
    }
    for key in sorted(start["files"].keys() | current.keys()):
        if start["files"].get(key) != current.get(key):
            changed.append(key)
    summary = {
        "scope": "authenticated localhost, Silent playback to Stage packet (no driver or render)",
        "start": start["at"],
        "end": end["at"],
        "seconds": end["elapsed"],
        "cycles": end["cycles"],
        "failures": len(bad),
        "changes_since_start": changed,
        "prediction": start["net"],
        "quality": start["quality"]["status"],
    }
    summary["complete"] = not bad and end["elapsed"] >= start["seconds"]
    for key in ("start_ms", "stop_ms", "tail_ms", "clock_diff_ms"):
        values = sorted(r[key] for r in good if r[key] is not None)
        if not values:
            continue
        summary[key] = {
            "n": len(values),
            "p50": round(values[ceil(0.5 * len(values)) - 1], 3),
            "p95": round(values[ceil(0.95 * len(values)) - 1], 3),
            "max": round(max(values), 3),
        }
        if key != "clock_diff_ms":
            threshold = {"start_ms": 200, "stop_ms": 300, "tail_ms": 100}[key]
            summary[key]["above_target"] = sum(v > threshold for v in values)
    for key in ("working_mb", "private_mb", "handles", "threads"):
        if good:
            summary[key] = {
                "first_cycle": good[0][key],
                "max": max(row[key] for row in good),
                "last_cycle": good[-1][key],
            }
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seconds", type=int, default=3660)
    parser.add_argument("--inspect", type=str, help="Recheck a session-* directory")
    args = parser.parse_args()
    if args.inspect:
        dest = (BASE / args.inspect).resolve()
        if dest.parent != BASE or not dest.name.startswith("session-"):
            parser.error("请输入本次 session-* 目录名")
    else:
        if not 1 <= args.seconds <= 43200:
            parser.error("--seconds 必须在 1 到 43200 之间")
        from session_soak import run

        dest = Path(tempfile.mkdtemp(dir=BASE, prefix="session-"))
        print(dest.name, flush=True)
        with tempfile.TemporaryDirectory(prefix="workspace-", dir=dest) as folder:
            run(args.seconds, dest / "events.jsonl", Path(folder))
    result = scan(dest / "events.jsonl")
    content = json.dumps(result, indent=2, ensure_ascii=False)
    if not args.inspect:
        (dest / "metrics.json").write_text(content + "\n", encoding="utf8")
    print(content, flush=True)
    return int(
        not result["complete"]
        or any(result.get(k, {}).get("above_target", 0) for k in ("start_ms", "stop_ms", "tail_ms"))
    )


if __name__ == "__main__":
    raise SystemExit(main())
