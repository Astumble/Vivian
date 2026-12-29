"""V27 offline rehearsal. All subprocesses use the same disposable file."""
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[2]


def _stage(lab, mode):
    return lab.stage(mode, query="青铜风铃 青铜风铃", expected="a", rebuild=True)


def _child(action, path):
    from vivian_agent.application.memory_v7.release import ReleaseLab

    class _Interrupted(ReleaseLab):
        def _move(self, db, revision, stack, action, key):
            super()._move(db, revision, stack, action, key)
            # Exit after the head update but before SQLite commits.
            os._exit(27)

    lab = (_Interrupted if action == "crash" else ReleaseLab).open(path, "demo")
    if action == "crash":
        report = _stage(lab, "bundle")
        lab.activate(report, lab.simulate_approval(report, confirm=True))
        raise AssertionError("crash hook missed")
    recovered = lab.recover()
    found = lab.search("青铜风铃 青铜风铃")
    hit = found["hits"][0]
    return dict(recovered=recovered, revision=lab.status()["revision"], mode=found["mode"],
                source=hit["id"], routes=sorted(hit.get("routes", {})), fallback=found["fallback"],
                new_write=lab.search("山谷雪松")["hits"][0]["id"] if recovered else None)


def _process(action, lab):
    cmd = [sys.executable, "-I", "-B", "-X", "utf8", str(Path(__file__).resolve()),
           action, str(lab.memory.path)]
    result = subprocess.run(cmd, capture_output=True, timeout=60)
    if result.returncode != (27 if action == "crash" else 0):
        raise RuntimeError(result.stderr.decode("utf8", "replace"))
    if action != "crash":
        return json.loads(result.stdout)


def interrupt(lab):
    _process("crash", lab)
    return _process("inspect", lab)


def demo():
    from vivian_agent import __version__
    from vivian_agent.application.memory import Memory
    from vivian_agent.application.memory_v7.release import ReleaseLab

    with TemporaryDirectory() as root:
        path = Path(root) / "stage8.db"
        lab = ReleaseLab.create(path, "demo")
        lab.memory.record("a", "青铜风铃", "青铜风铃")
        results = []
        historic = json.loads((ROOT / "reports/v7/V26/holdout.json").read_bytes())
        try:
            lab.simulate_approval(historic, confirm=True)
        except PermissionError as exc:
            rejected = str(exc)
        else:
            raise AssertionError("foreign report accepted")
        for mode in ("plugin", "bundle", "engine"):
            report = _stage(lab, mode)
            try:
                lab.activate(report)
            except PermissionError as exc:
                refused = str(exc)
            else:
                raise AssertionError("missing approval accepted")
            revision = lab.activate(report, lab.simulate_approval(report, confirm=True))
            cold = _process("inspect", lab)
            assert cold["mode"] == mode and cold["source"] == "a" and not cold["fallback"]
            assert cold["revision"] == revision and not cold["recovered"]
            results.append(dict(cold=cold, evaluation=report["evaluation"], index=report["index"],
                                unapproved=refused, report_digest=lab.status()["report"]))
        trail = []
        for expected in ("bundle", "plugin"):
            revision = lab.rollback(expected_revision=revision, confirm=True)
            cold = _process("inspect", lab)
            assert cold["mode"] == expected and cold["revision"] == revision
            trail.append(cold)
        lab.memory.record("b", "山谷雪松", "保留")
        crash = interrupt(lab)
        assert crash["mode"] == "plugin" and crash["revision"] == revision
        assert crash["recovered"] and crash["new_write"] == "b"
        lab.rollback(expected_revision=revision, confirm=True)
        final = _process("inspect", lab)
        assert final["mode"] == "sparse" and lab.search("山谷雪松")["hits"][0]["id"] == "b"
        assert Memory(path, "demo").engine == "sparse"
        return dict(version=__version__, data="synthetic", approval="simulated", release=None,
                    historical_report=rejected, switches=results, rollbacks=trail, crash=crash,
                    final=final, retained_after_rollback="b", default_engine="sparse")


if __name__ == "__main__":
    sys.path[:0] = [str(ROOT), str(ROOT / "app/src")]
    data = demo() if len(sys.argv) == 1 else _child(*sys.argv[1:])
    print(json.dumps(data, ensure_ascii=False, indent=2))
