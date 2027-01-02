"""Validate the public source tree and basic offline storage without a user profile."""
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
PRODUCT = ROOT / "windows/Vivian_0.8.3_20270101_win"


def check_layout():
    names = subprocess.check_output(["git", "-C", str(ROOT), "ls-files", "-z"]).decode("utf-8")
    files = {Path(n) for n in names.split("\0") if n}
    product = PRODUCT.relative_to(ROOT)
    required = ["app/desktop.py", "scripts/Vivian.cs", "harness/LICENSE",
                "app/src/vivian_agent/ui/radar/LICENSE", "package-lock.json"]
    assert all(product / n in files for n in required)
    assert {Path(n) for n in ("LICENSE", "THIRD_PARTY_NOTICES.md", "docs/DEPENDENCIES-0.8.3.md")} <= files
    for f in files:
        if f.parts[0] == "windows":
            assert f == Path("windows/.gitattributes") or f.is_relative_to(product)
        assert not set(f.parts).intersection({"qa", "reports", ".scratch", "tests", "vector_lab", "_archive"})
        assert f.suffix.lower() not in {".exe", ".dll", ".zip", ".onnx", ".wav", ".sqlite", ".db"}
        if f.suffix == ".py":
            compile((ROOT / f).read_bytes(), str(f), "exec")
    print("Single Windows product, notices and Python syntax verified.")


def check_workspace():
    sys.path[:0] = [str(PRODUCT / f) for f in (".", "app/src", "app", "harness/python/sdk/src")]
    from vivian_agent.application.memory import Memory

    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "memory.sqlite"
        first = Memory(path, "first")
        assert first.record("one", "Where is the notebook?", "On the bookshelf.")
        assert first.search("notebook")[0]["id"] == "one"
        assert not Memory(path, "second").search("notebook")
    print("Local search and project separation verified.")


if __name__ == "__main__":
    check_layout()
    check_workspace()
