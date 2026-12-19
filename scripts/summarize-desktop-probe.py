"""Read timing and process samples emitted by the native desktop probes."""
import argparse
import csv
import json
import math
from pathlib import Path
import re
import statistics


def summary(values):
    if not values:
        return None
    values = sorted(values)
    return dict(samples=len(values), p50=statistics.median(values),
                p95=values[math.ceil(len(values) * .95) - 1], max=values[-1])


def collect(path):
    logs = path / "workspace/.m11-tmp"
    timing = {"frame_intervals_ms": [], "send_feedback_ms": [], "downstream_visible_ms": [], "downstream_dom_ms": [],
              "launch_to_editor_ms": []}
    launch = path / "launched-ms.txt"
    for log in logs.glob("js-console-*.log"):
        for line in log.read_text(encoding="utf-8").splitlines():
            if " FRAME_INTERVALS " in line:
                timing["frame_intervals_ms"].extend(json.loads(line.split(" FRAME_INTERVALS ", 1)[1]))
            for marker, key in (("SEND_FEEDBACK_MS", "send_feedback_ms"),
                                ("DOWNSTREAM_VISIBLE_MS", "downstream_visible_ms"),
                                ("DOWNSTREAM_DOM_MS", "downstream_dom_ms"),
                                ("FIRST_EDITABLE_EPOCH_MS", "launch_to_editor_ms")):
                match = re.search(r" " + marker + r" ([0-9.]+)", line)
                if match:
                    value = float(match[1])
                    if marker == "FIRST_EDITABLE_EPOCH_MS" and launch.is_file():
                        value -= int(launch.read_text())
                    timing[key].append(value)
    result = {name: summary(values) for name, values in timing.items()}
    result["frames_over_16_7_ms"] = sum(v > 16.7 for v in timing["frame_intervals_ms"])
    resources = path / "resources.csv"
    if resources.is_file():
        with resources.open(newline="") as file:
            rows = list(csv.DictReader(file))
        if rows:
            result["elapsed_sample_s"] = float(rows[-1]["elapsed_s"])
            for key in ("process_tree_working_set_bytes", "process_tree_cpu_s"):
                if key in rows[-1]:
                    result[key] = summary([float(row[key]) for row in rows])
    outcome = path / "result.json"
    geometry = path / "geometry-dispatch.csv"
    if geometry.is_file():
        with geometry.open(newline="") as file:
            result["move_window_ms"] = summary([float(row["move_window_ms"]) for row in csv.DictReader(file)])
    if outcome.is_file():
        result["outcome"] = json.loads(outcome.read_text(encoding="utf-8"))
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("probe", type=Path, nargs="+")
    args = parser.parse_args()
    print(json.dumps({p.name: collect(p) for p in args.probe}, ensure_ascii=False, indent=2))
