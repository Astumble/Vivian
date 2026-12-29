"""Independent, offline V26 controller. Only the controller opens the answer key."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
if __name__ == "__main__":
    sys.path.insert(0, str(ROOT / "app/src"))

from qa.benchmarks.evaluation import frozen_plan, score
from qa.retrieval.corpus import load_inputs, load_gold
from qa.selection import select
from vivian_agent import __version__

WORKER_FILES = ("app/pyproject.toml", "qa/selection/worker.py", "contracts/v1/__init__.py",
                "qa/routing/__init__.py", "qa/variants/benchmark.py",
                "app/src/vivian_agent/__init__.py", "app/src/vivian_agent/build_info.py",
                "app/src/vivian_agent/infrastructure/turn_store.py",
                "app/src/vivian_agent/infrastructure/storage.py", "app/src/vivian_agent/shared/atomic_io.py")


def fingerprint(value):
    return sha256(json.dumps(value, sort_keys=True, allow_nan=False).encode()).hexdigest()


def make_plan():
    old = frozen_plan()
    calibration = json.loads((ROOT/"reports/v7/V22/fusion.json").read_bytes())["calibration"]
    if calibration["split"] != "dev" or calibration["model"] != "hash384-v1":
        raise ValueError("INVALID_CALIBRATION")
    files = ["app/pyproject.toml", "qa/routing/__init__.py", "qa/variants/benchmark.py",
             "contracts/v1/__init__.py", "qa/benchmarks/evaluation.py", "qa/retrieval/corpus.py",
             "qa/benchmarks/fusion.py", "reports/v7/V22/fusion.json", "requirements/requirements.lock"]
    files.extend(p.relative_to(ROOT).as_posix() for p in (ROOT/"qa/selection").glob("*.py"))
    files.extend(p.relative_to(ROOT).as_posix() for p in
                 (ROOT/"app/src/vivian_agent/application/memory_v7").rglob("*.py"))
    code = {k: sha256((ROOT/k).read_bytes()).hexdigest() for k in sorted(set(files).union(WORKER_FILES))}
    return dict(version=__version__, build=old["build"], code=code, data=old["data"],
                split="holdout", tuning="dev", model=calibration["model"],
                weights=calibration["weights"], cutoff=calibration["cutoff"],
                engines=["sparse", "personal-v1", "personal-lite", "fusion", "fusion-ellipse"],
                k=5, warm_iterations=5, seed=23, dimensions=[384, 128, 32],
                ellipse=dict(blend=.2, rank=4, dev_contrasts={"D03":"s97", "D14":"s40"}),
                policy=dict(critical=["cross_project", "error_code"], preserve="top1_and_top3_per_critical_case",
                            no_regression=["hit1", "hit3", "false_recalls"], checks=[
                                "scope", "privacy", "recovered", "stable", "intact", "cost"],
                            maximize=["hit1", "hit3"], minimize=["false_recalls", "p95_ms", "peak_bytes"],
                            max_cost_micro_cny=0, stage="E1"), release_allowed=False)


def freeze(path):
    plan = make_plan()
    with path.open("x", encoding="utf8") as out:
        json.dump(plan, out, ensure_ascii=False, indent=2)
    return plan


def validate(path):
    plan = json.loads(path.read_bytes())
    if fingerprint(plan) != fingerprint(make_plan()):
        raise ValueError("PLAN_CHANGED")
    return plan


def request(plan, engine, sources, questions):
    if engine not in plan["engines"]:
        raise ValueError("UNKNOWN_CANDIDATE")
    payload = dict(engine=engine, repeat=plan["warm_iterations"], seed=plan["seed"],
                   weights=plan["weights"], cutoff=plan["cutoff"], blend=plan["ellipse"]["blend"],
                   sources=[dict(id=s.id, project=s.project, prompt=s.prompt, answer=s.answer) for s in sources],
                   queries=[dict(project=q.project, query=q.query) for q in questions])
    if engine == "fusion-ellipse":
        dev_docs, dev_queries = load_inputs("dev")
        texts = {s.id: s.prompt+" "+s.answer for s in dev_docs}
        dev_key = load_gold("dev")
        payload["training"] = [
            [q.query, texts[dev_key[q.id].source_id], texts[plan["ellipse"]["dev_contrasts"][q.id]]]
            for q in dev_queries if q.id in plan["ellipse"]["dev_contrasts"]]
    return payload


def run_worker(payload):
    """Two fresh interpreters per recipe. Never copy the item bank, controller or score sheet."""
    import os
    import shutil
    import sqlite3
    import subprocess
    from tempfile import TemporaryDirectory
    with TemporaryDirectory() as folder:
        work = Path(folder)
        for file in WORKER_FILES:
            (work/file).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ROOT/file, work/file)
        base = Path("app/src/vivian_agent/application")
        for file in list((ROOT/base).glob("*.py")) + list((ROOT/base/"memory_v7").rglob("*.py")):
            target = work/file.relative_to(ROOT)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(file, target)
        env = {"TEMP": folder, "TMP": folder, "OPENBLAS_NUM_THREADS":"1", "OMP_NUM_THREADS":"1"}
        if os.name == "nt":
            env["SystemRoot"] = os.environ["SystemRoot"]

        def invoke(restart):
            proc = subprocess.run([sys.executable, "-I", "-B", "-X", "utf8", "qa/selection/worker.py"],
                    cwd=work, capture_output=True, text=True, encoding="utf8", timeout=120, env=env,
                    input=json.dumps(dict(payload, restart=restart)))
            if proc.returncode:
                raise RuntimeError("WORKER_FAILED " + proc.stderr[-650:])
            return json.loads(proc.stdout)

        def intact():
            from contextlib import closing
            with closing(sqlite3.connect((work/"run.db").as_uri()+"?mode=ro", uri=True)) as db:
                original = sorted((s["id"],s["project"],s["prompt"],s["answer"]) for s in payload["sources"])
                actual = sorted(db.execute("SELECT id,project,prompt,answer FROM sessions"))
                return db.execute("PRAGMA integrity_check").fetchone()[0]=="ok" and actual == original
        run = invoke(False)
        original = intact()
        replay = invoke(True)
        run.update(recovered=run["rankings"]==replay["rankings"], intact=original and intact(),
                   peak_bytes=replay["peak_bytes"], privacy=run["privacy"] and replay["privacy"],
                   violations=sorted(set(run["violations"] + replay["violations"])))
        return run


def assess(sources, questions, gold, rankings, baseline, critical=("cross_project", "error_code")):
    """Only IDs leave the worker. Check against the trusted source map before scoring."""
    scope = {s.id:s.project for s in sources}
    violations, losses = set(), []
    if len(rankings) != len(questions) or len(baseline) != len(questions):
        raise ValueError("INCOMPLETE_RUN")
    results, control, labels, groups = {}, {}, {}, {}
    for question, ids, old in zip(questions, rankings, baseline, strict=True):
        if (not isinstance(ids, list) or any(type(k) is not str for k in ids)
                or len(ids) > 5 or len(set(ids)) != len(ids)):
            raise ValueError("INVALID_RANKING")
        if any(scope.get(key) != question.project for key in ids):
            violations.add("PROJECT_DENIED")
        qid = question.id
        target, group = gold[qid].source_id, gold[qid].group
        if target is not None and scope.get(target) != question.project:
            raise ValueError("INVALID_LABEL")
        results[qid], control[qid], labels[qid] = ids, old, target
        groups.setdefault(group, []).append(qid)
        if group in critical and any(target in old[:k] and target not in ids[:k] for k in (1, 3)):
            losses.append(qid)
    stats = score(labels, results, control)
    for failure in stats["failures"]:
        failure["group"] = gold[failure["id"]].group
    stats["groups"] = {group:dict(count=len(keys),
                            hit1=sum(labels[k] in results[k][:1] for k in keys),
                            hit3=sum(labels[k] in results[k][:3] for k in keys),
                            false_recalls=sum(labels[k] is None and bool(results[k]) for k in keys))
                       for group, keys in groups.items()}
    return dict(stats, critical_losses=losses, violations=sorted(violations))


def seal(plan, results, split):
    from contracts.v1 import Evaluation
    decision = select(results)
    binding = fingerprint(plan)
    run_id = fingerprint([binding, split, results])
    wires = {}
    for name, metrics in results.items():
        item = Evaluation(version="1", kind="evaluation", project_id="synthetic-v26",
                          run_id=run_id, build=plan["build"], profile=name,
                          dataset=plan["data"]["version"]+"/"+split,
                          metrics={k:float(v) for k, v in metrics.items() if type(v) in (int, float)},
                          violations=tuple(decision["rejected"].get(name, [])), fallback_id="sparse")
        wires[name] = item.model_dump()
    report = dict(run_id=run_id, plan_id=binding, split=split, version=plan["version"],
                  results=results, evaluations=wires, decision=decision)
    return dict(report, digest=fingerprint(report))


def verify(report, plan):
    if (report["split"] not in ("dev", "holdout") or
            fingerprint(report) != fingerprint(seal(plan, report["results"], report["split"]))):
        raise ValueError("REPORT_CHANGED")
    return True


def check_data(plan, split):
    for name, expected in plan["data"]["sha256"].items():
        if name.startswith(("qa/retrieval/dev.", f"qa/retrieval/{split}.")):
            if sha256((ROOT/name).read_bytes()).hexdigest() != expected:
                raise ValueError("DATA_CHANGED")


def evaluate(path, *, rehearsal=False):
    plan = validate(path)
    split = "dev" if rehearsal else "holdout"
    check_data(plan, split)
    sources, questions = load_inputs(split)
    runs = {}
    for name in plan["engines"]:
        payload = request(plan, name, sources, questions)
        runs[name] = run_worker(payload)
        validate(path)
        check_data(plan, split)
    # Answer keys are never copied into ranking processes. No selection before all rankings exist.
    gold = load_gold(split)
    if set(gold) != {q.id for q in questions}:
        raise ValueError("KEY_MISMATCH")
    baseline = runs["sparse"]["rankings"]
    for run in runs.values():
        stats = assess(sources, questions, gold, run["rankings"], baseline, plan["policy"]["critical"])
        stats["violations"] = sorted(set(stats["violations"] + run["violations"]))
        run.update(stats, cost_micro_cny=0)
    validate(path)
    check_data(plan, split)
    return seal(plan, runs, split)


def main():
    parser = argparse.ArgumentParser()
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--freeze", type=Path)
    mode.add_argument("--rehearse", type=Path)
    mode.add_argument("--holdout", type=Path)
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    if args.freeze:
        print(fingerprint(freeze(args.freeze)))
        return
    if not args.out or args.out.exists():
        parser.error("Choose a new output file")
    path = args.rehearse or args.holdout
    report = evaluate(path, rehearsal=bool(args.rehearse))
    verify(report, validate(path))
    with args.out.open("x", encoding="utf8") as fp:
        json.dump(report, fp, indent=2, ensure_ascii=False, allow_nan=False)
    verify(json.loads(args.out.read_bytes()), validate(path))
    print(report["split"], report["digest"], report["decision"])


if __name__ == "__main__":
    main()
