"""Offline verification runner. All fixtures and practice windows are project-owned."""

import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / p) for p in (".", "app", "app/src", "harness/python/sdk/src")]
REPORTS = ROOT / "reports/interaction"
PY = [sys.executable, "-I", "-B", "-X", "utf8"]
QA = ROOT / "qa/interaction"


def doctor():
    from native_app.interaction.commands import doctor as check

    result = check()
    assets = [
        "Interaction.vbs",
        "app/native_app/interaction/LocalOcr.exe",
        "harness/vivian/interaction-tool.mjs",
        "reports/gsv_training/clips.json",
        "reports/interaction/fixtures/phrases.json",
        "reports/interaction/speech-20261229-011528/test.wav",
        "reports/gsv_training/samples/fixture-01.wav",
        "reports/gsv_training/samples/fixture-02.wav",
        "reports/gsv_training/samples/fixture-03.wav",
    ]
    for rel in assets:
        if not (ROOT / rel).is_file():
            result["issues"].append("缺少 " + rel)
    result["available"] = not result["issues"]
    print(json.dumps(result, ensure_ascii=False), flush=True)
    return result


def main():
    parser = argparse.ArgumentParser()
    options = parser.add_mutually_exclusive_group()
    for mode in ("doctor", "quick", "full", "integration", "soak"):
        options.add_argument("--" + mode, action="store_true")
    args = parser.parse_args()
    os.chdir(ROOT)
    checks = doctor()
    if args.doctor:
        return int(not checks["available"])
    out = REPORTS / time.strftime("verify-%Y%m%d-%H%M%S")
    out.mkdir(parents=True)
    print(out, flush=True)
    env = os.environ.copy()
    for key in (
        "VIVIAN_VOICE_URL",
        "VIVIAN_VOICE_ID",
        "VIVIAN_VOICE_KEY",
        "DEEPSEEK_API_KEY",
        "VIVIAN_SHARED_PROJECTS",
        "VIVIAN_LEARNING_PROJECTS",
        "VIVIAN_TARGET_PROJECT",
        "M9_JS_AFTER_LOAD",
        "M9_AUTO_CLOSE_MS",
        "M9_CAPTURE_DIR",
        "M9_CAPTURE_TIMES",
    ):
        env.pop(key, None)
    env.update(
        VIVIAN_HOME=str(out / "data"),
        VIVIAN_BASE_URL="http://127.0.0.1:1",
        VIVIAN_API_KEY="",
        VIVIAN_LEARN="0",
        FUSION_WORKSPACE=str(out / "workspace"),
        PYTHONDONTWRITEBYTECODE="1",
    )
    files = [
        *(ROOT / "app/native_app/interaction").glob("*.*"),
        *(ROOT / "app/native_app/live2d").glob("*.*"),
        *(ROOT / "app/native_app").glob("*.py"),
        *(ROOT / "app/src/vivian_agent/ui/app").glob("*.js"),
        ROOT / "app/src/vivian_agent/ui/desktop.css",
        ROOT / "requirements/face.lock",
        ROOT / "app/native_app/gsv_training/worker.py",
        ROOT / "qa/live2d/desktop_probe.py",
        *(ROOT / "tests/interaction").glob("test_*.py"),
        *(ROOT / "tests/desktop_guide").glob("test_*.py"),
        *QA.glob("*.py"),
        ROOT / "harness/vivian/interaction-tool.mjs",
        ROOT / "scripts/interaction_preview.py",
        ROOT / "models/face-landmarker/face_landmarker.task",
    ]
    result = dict(
        doctor=checks,
        files={str(p.relative_to(ROOT)): sha256(p.read_bytes()).hexdigest() for p in files},
        runs=[],
    )

    def run(label, *argv):
        print("运行 " + label, flush=True)
        log = out / (label + ".log")
        start = time.perf_counter()
        before = set(REPORTS.iterdir())
        with log.open("wb") as f:
            code = subprocess.call(
                [*PY, *argv], env=env, stdout=f, stderr=subprocess.STDOUT, cwd=ROOT
            )
        # Other probes can run in parallel. Never attribute their outputs to pytest.
        prefix = {
            "desktop_probe": "windows-",
            "agent_desktop": "desktop-agent-",
            "ui_probe": "ui-",
            "workbench_ui": "lab-",
            "controls": "controls-",
            "control_edges": "controls-",
            "cloud_probe": "cloud-",
            "voice_journey": "journey-",
            "segments_probe": "segments-",
            "train_journey": "training-",
            "stability": "session-",
        }.get(label)
        fresh = sorted(
            p.name
            for p in set(REPORTS.iterdir()) - before
            if prefix and p.name.startswith(prefix) and (p.is_dir() or p.suffix == ".jsonl")
        )
        record = dict(
            name=label, code=code, seconds=round(time.perf_counter() - start, 3), output=fresh
        )
        result["runs"].append(record)
        (out / "report.json").write_text(
            json.dumps(result, ensure_ascii=False, indent=2), encoding="utf8"
        )
        print(("通过 " if not code else "失败 ") + label + f"  {record['seconds']} s", flush=True)
        if code:
            print(log.read_text(encoding="utf8", errors="replace")[-800:], flush=True)
        return record

    if not args.soak:
        suites = [
            "tests/interaction",
            "tests/desktop_guide",
            "tests/test_layout.py",
            "tests/gsv_training/test_interaction_contract.py",
            "tests/live2d/test_harness.py",
            "tests/v8/test_desktop.py",
        ]
        if args.full or args.integration:
            suites = [
                "tests/interaction",
                "tests/live2d",
                "tests/desktop_guide",
                "tests/test_layout.py",
                "tests/gsv_training/test_interaction_contract.py",
                "tests/v7",
                "tests/v8",
                "tests/test_memory.py",
                "tests/test_workbench.py",
                "tests/test_engine.py",
                "tests/test_m02_evidence.py",
            ]
            suites.extend(
                "tests/gsv_training/test_" + name + ".py"
                for name in (
                    "dialogue",
                    "voicing",
                    "compose",
                    "inflight",
                    "fast_asr",
                    "short_speech",
                    "noise",
                    "timbre",
                    "relevance",
                    "cloud_reply",
                    "stage_feedback",
                )
            )
        run(
            "regression",
            "-m",
            "pytest",
            "-c",
            "pytest.ini",
            "-q",
            "--tb=short",
            "-o",
            "junit_family=legacy",
            *suites,
            "--junitxml=" + str(out / "tests.xml"),
        )
        for name in (
            "desktop_probe",
            "background_probe",
            "mfc_probe",
            "interruption_probe",
            "agent_desktop",
            "draft_probe",
            "ui_probe",
        ):
            run(name, QA / (name + ".py"))
        if args.full or args.integration:
            run("control_edges", QA / "quick_probe.py", "--narrow", "--edges")
            run("controls", QA / "quick_probe.py", "--asr")
            run("prediction_probe", QA / "prediction_probe.py")
            run("workbench_ui", QA / "ui_probe.py", "--workbench")
            for name in ("cloud_probe", "voice_journey", "segments_probe", "train_journey"):
                run(name, QA / (name + ".py"))
    if args.full or args.soak:
        info = run("stability", QA / "session_soak.py", "--seconds", "3660")
        logs = [
            REPORTS / n for n in info["output"] if n.startswith("session-") and n.endswith(".jsonl")
        ]
        if len(logs) != 1:
            raise RuntimeError("请核对本次稳定性日志")
        run("timing", QA / "timing.py", logs[0], "--out", out / "metrics.json")
    print("报告 " + str(out / "report.json"), flush=True)
    return int(not checks["available"] or any(r["code"] for r in result["runs"]))


if __name__ == "__main__":
    raise SystemExit(main())
