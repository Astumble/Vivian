"""Verify already collected local artifacts, without creating a new room or opening UI."""

import argparse
import json
from pathlib import Path
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[2]
REPORT = ROOT / "reports/live2d"


def read(path):
    return json.loads(path.read_text("utf-8-sig"))


def lines(path):
    return [json.loads(row) for row in path.read_text("utf-8-sig").splitlines()]


def check_build(name, from_png):
    folder = REPORT / name
    jobs = lines(folder / "build.jsonl")
    assert all(r["result"]["ok"] for r in jobs)
    assert all(r["result"]["status"] == "done" for r in jobs if r["result"].get("task"))
    project = folder / "workspace/VivianLive2D/characters/sample"
    meta = read(project / "project.json")
    assert meta["built"] == meta["library"] and meta["mode"] == "analytic"
    assert not meta["approved"]
    layers = read(project / meta["revision"] / "layers.json")["layers"]
    if from_png:
        creations = [r for r in jobs if r["op"] == "layer.create" and r["args"]["source"].startswith("part-")]
        assert [r["result"]["result"]["count"] for r in creations] == list(range(1, 42))
    assert len(layers) == 41
    assert read(project / meta["binding"] / "quality.json")["passed"]
    assert (project / meta["binding"] / "rig.json").is_file()
    output = project / meta["built"]
    model = output / "output/model_Preview"
    for suffix in ("physics3.json", "model3.json", "moc3"):
        assert (model / ("Preview." + suffix)).stat().st_size > 0
    audit = read(output / "verification.json")
    assert audit["pass"] and audit["physics_gate_pass"] and audit["visual_review"] == "required"
    return dict(revision=meta["built"], poses=audit["poses_tested"], layers=len(layers))


def check_panel(name):
    folder = REPORT / name
    records = lines(folder / "observations.jsonl")
    captures = {r["capture"]: r["state"] for r in records if "capture" in r}
    assert any(r.get("console_verified") for r in records)
    assert records[-1]["finished"] >= 35
    for point, target in (("motion", "fish"), ("preview", "sample"), ("thinking", "sample"), ("fish", "fish")):
        for surface in ("pet", "panel"):
            row = captures[point]["clients"][surface]
            assert row["model"] == target and not row["error"] and row["frames"] > 1
            assert (folder / f"{point}-{surface}.png").stat().st_size > 1024
    assert read(folder / "closed.json")["stage_listener_closed"]
    return dict(console=True, models=[captures[c]["model"] for c in ("motion", "preview", "fish")])


def check_training():
    metrics, test = lines(REPORT / "training.jsonl")
    assert test == read(REPORT / "inference.json")
    saved = read(REPORT / "training" / (metrics["id"] + ".json"))
    bundled = ROOT / "app/native_app/live2d/seed"
    default = read(bundled / "active.json")["id"]
    assert read(bundled / (default + ".json"))["weights"] == saved["weights"]
    assert set(metrics["situations"]["train"]).isdisjoint(metrics["situations"]["test"])
    return dict(version=default, network=metrics["accuracy"], baseline=metrics["rules"])


def suite(name):
    row = ET.parse(REPORT / (name + ".xml")).getroot().find("testsuite")
    assert all(int(row.get(key)) == 0 for key in ("errors", "failures", "skipped"))
    return int(row.get("tests"))


def check_long(name):
    report = read(REPORT / name / "metrics.json")
    assert report["continuous"]
    outcomes = report["outcomes"]
    assert any(o["action"] == "comfort" and o["scene"] == "success" for o in outcomes)
    assert any(o["suppressed"] and o["scene"] == "greet" for o in outcomes)
    assert any(o["action"] == "still" and o["scene"] == "quiet" for o in outcomes)
    assert any(o["op"] == "motion.stop" for o in outcomes)
    return {k: report[k] for k in ("seconds", "continuous", "latency_target", "mean_fps_target", "versions")}


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--ui", default="preview-final")
    parser.add_argument("--long", nargs="*", default=[])
    options = parser.parse_args()
    result = dict(
        psd=check_build("assembly", False),
        png=check_build("layers", True),
        ui=check_panel(options.ui),
        training=check_training(),
        suites={k: suite(k) for k in ("regression", "acceptance-suite", "texture")},
        stability={name: check_long(name) for name in options.long},
    )
    print(json.dumps(result, ensure_ascii=False, indent=2))
