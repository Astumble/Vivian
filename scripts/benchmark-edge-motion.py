"""Compare geometry cost with a deterministic 20-window, 50-edge layout."""
import argparse
import json
import logging
import math
from pathlib import Path
import random
import statistics
import sys
from time import perf_counter_ns

from PySide6.QtCore import QRect


class Window:
    def __init__(self, x, y):
        self.bounds = QRect(x, y, 220, 140)

    def frameGeometry(self):
        return self.bounds

    def isVisible(self):
        return True


def measure(source, samples):
    sys.path.insert(0, str(source.resolve()))
    from native_app import edge_router, edge_routes

    windows = {str(i): Window(i % 5 * 280, i // 5 * 190) for i in range(20)}
    pairs = [(a, b) for a in windows for b in windows if int(a) < int(b)]
    edges = [{"id": f"{a}-{b}", "from": a, "to": b} for a, b in random.Random(13).sample(pairs, 50)]
    touching = [edge for edge in edges if "0" in (edge["from"], edge["to"])]
    results = {}
    for name in ("all_routes", "moving_endpoints"):
        windows["0"].bounds.moveLeft(0)
        for i in range(samples + 1):
            windows["0"].bounds.translate(2, 0)
            start = perf_counter_ns()
            if name == "all_routes":
                for edge in edges:
                    edge_routes.route_edge(edge, windows[edge["from"]], windows[edge["to"]], windows)
            else:
                for edge in touching:
                    a, b = (windows[edge[side]].bounds.getRect() for side in ("from", "to"))
                    edge_router.route(a, "", b, "")
            if i:
                results.setdefault(name, []).append((perf_counter_ns() - start) / 1e6)
    return summarize(results)


def measure_snap(source, samples):
    sys.path.insert(0, str(source.resolve()))
    from native_app import edge_preview, edge_routes

    windows = {str(i): Window(i % 5 * 280, i // 5 * 190) for i in range(20)}
    target = windows["19"]
    target.note_id = "19"
    click = (target.bounds.center().x(), target.bounds.center().y())
    results = {"synchronous_snap_geometry": [], "background_snap_ui_geometry": []}
    for _ in range(samples):
        windows["0"].bounds.translate(2, 0)
        start = perf_counter_ns()
        key = edge_preview.snap_key(windows, "0", "right", click, target)
        edge_routes.settled_path(*key)
        results["synchronous_snap_geometry"].append((perf_counter_ns() - start) / 1e6)
        start = perf_counter_ns()
        edge_preview.snap_key(windows, "0", "right", click, target)
        edge_preview.route_preview(windows, "0", "right", [], click, None)
        results["background_snap_ui_geometry"].append((perf_counter_ns() - start) / 1e6)
    return summarize(results)


def summarize(results):
    return {key: {"samples_ms": values, "p50_ms": statistics.median(values),
                  "p95_ms": sorted(values)[math.ceil(len(values) * .95) - 1]}
            for key, values in results.items()}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--samples", type=int, default=30)
    parser.add_argument("--snap-preview", action="store_true")
    args = parser.parse_args()
    logging.disable(logging.CRITICAL)
    run = measure_snap if args.snap_preview else measure
    args.output.write_text(json.dumps(run(args.source, args.samples), indent=2), encoding="utf-8")
