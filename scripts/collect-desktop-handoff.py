"""Copy generated evidence and pack the desktop source for handoff."""
import argparse
import hashlib
from pathlib import Path
import shutil
import zipfile


ROOT = Path(__file__).resolve().parents[1]


def source_archive(out):
    paths = [path for folder in ("vivian_agent", "native_app", "tests_ours", "docs", "scripts", "tools")
             for path in (ROOT / folder).rglob("*")
             if path.is_file() and path.suffix != ".pyc"
             and not {"__pycache__", ".runtime", ".pytest_cache"}.intersection(path.relative_to(ROOT).parts)]
    paths += [ROOT / name for name in ("AGENTS.md", "SETUP.md", "PROMPT-SPEC.md", "run.cmd", "run.ps1")]
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as archive:
        for path in sorted(set(paths)):
            archive.write(path, path.relative_to(ROOT))
    with zipfile.ZipFile(out) as archive:
        assert archive.testzip() is None
        for name in archive.namelist():
            assert archive.read(name) == (ROOT / name).read_bytes(), name


def evidence(out, work):
    out.mkdir(parents=True, exist_ok=True)
    files = {
        "tests-ship.txt": "pytest.txt",
        "ship-payload.txt": "installer-payload.txt",
        "migration-result.json": "migration.json",
        "list-before.json": "listing-before.json",
        "list-after.json": "listing-after.json",
        "webview-probe/results.txt": "webview2-single-monitor.txt",
        "ship-restart/result.json": "restart.json",
        "ship-restart/restored/main-4000.png": "restart-workbench.png",
        "ship-daily/resources.csv": "packaged-20x50-resources.csv",
        "ship-daily/result.json": "packaged-20x50-result.json",
        "ship-daily/main-32000.png": "packaged-20x50.png",
        "ship-daily-final/resources.csv": "packaged-20x50-retest-resources.csv",
        "ship-daily-final/result.json": "packaged-20x50-retest-result.json",
        "release-soak/resources.csv": "100x200-initial-samples.csv",
        "release-soak/result.json": "100x200-initial-result.json",
        "ship-soak/resources.csv": "100x200-final-samples.csv",
        "ship-soak/result.json": "100x200-final-result.json",
        "ship-metrics.json": "desktop-timings.json",
    }
    for source, dest in files.items():
        path = work / source
        if path.is_file():
            shutil.copyfile(path, out / dest)
    for name in ("qt-legacy-compat", "ship-core", "ship-daily-final", "ship-soak"):
        probe = work / name
        target = out / name
        target.mkdir(exist_ok=True)
        for path in probe.glob("main-*.png" if name == "ship-daily-final" else "*.png"):
            shutil.copyfile(path, target / path.name)
        for item in ("resources.csv", "result.json"):
            path = probe / item
            if path.is_file():
                shutil.copyfile(path, target / path.name)
        markers = ("FRAME_INTERVALS", "FIRST_EDITABLE_EPOCH_MS", "DOWNSTREAM_VISIBLE_MS", "SEND_FEEDBACK_MS")
        lines = []
        for log in (probe / "workspace/.m11-tmp").glob("js-console-*.log"):
            for line in log.read_text(encoding="utf-8").splitlines():
                if any(" " + marker + " " in line for marker in markers):
                    lines.append(line)
        if lines:
            (target / "raw-timings.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bundle", action="store_true")
    args = parser.parse_args()
    handoff = ROOT / "dist/handoff"
    handoff.mkdir(parents=True, exist_ok=True)
    evidence(handoff / "desktop-evidence", ROOT / ".handoff-tmp/commercial")
    archive = handoff / "VivianAgent-Desktop-Source.zip"
    if args.bundle:
        source_archive(archive)
    installer = handoff / "VivianAgent-Setup-x64.exe"
    with (handoff / "VivianAgent-SHA256.txt").open("w", encoding="ascii") as file:
        for path in (archive, installer):
            if path.is_file():
                with path.open("rb") as binary:
                    digest = hashlib.file_digest(binary, "sha256").hexdigest()
                print(digest, path.name, file=file)
