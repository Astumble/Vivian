"""重放公开案例。仅用固定发行版，默认只将结果写入标准输出。"""
import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

QA = Path(__file__).resolve().parent
WORK = QA.parents[1]
PROJECT = QA.parents[2]
if PROJECT.name == "current_test_version" and PROJECT.parent.name == "VivianLab":
    PROJECT = PROJECT.parents[1] / "VivianAgent"
RELEASE = PROJECT / "Vivian_0.8.0_20261228_win"
REPORTS = WORK / "reports" / "M01"
MODES = ("none", "sparse", "hybrid")


def fingerprint(root):
    digest = hashlib.sha256()
    for file in sorted(f for f in root.rglob("*") if f.is_file()):
        digest.update(file.relative_to(root).as_posix().encode())
        digest.update(hashlib.sha256(file.read_bytes()).digest())
    return digest.hexdigest()


def probe(stage, root, data=None):
    env = {key: os.environ[key] for key in ("SystemRoot", "WINDIR", "PATH", "COMSPEC",
                                           "NUMBER_OF_PROCESSORS", "PROCESSOR_ARCHITECTURE")
           if key in os.environ}
    env.update({key: str(root) for key in ("TMP", "TEMP", "HOME", "USERPROFILE",
                                         "LOCALAPPDATA", "APPDATA")})
    env.update(VIVIAN_HOME=str(root / "data"), VIVIAN_LEARN="0", M01_SANDBOX=str(root))
    result = subprocess.run(
        [sys.executable, "-I", "-B", "-X", "utf8", str(QA / "_probe.py"), stage],
        input=json.dumps(data, ensure_ascii=False), cwd=root, env=env, encoding="utf-8",
        capture_output=True, timeout=150)
    if result.returncode:
        raise RuntimeError(f"{stage} 无法执行\n{result.stderr[-2000:]}")
    return json.loads(result.stdout)


def replay(check=False):
    if not sys.flags.isolated or not sys.dont_write_bytecode:
        raise RuntimeError("需要 -I -B")
    if Path(sys.prefix).resolve() != (RELEASE / ".venv").resolve():
        raise RuntimeError("请使用原版 .venv 的 Python")
    with tempfile.TemporaryDirectory(prefix="m01-", dir=QA) as folder:
        base = Path(folder)
        run = base / "run"
        run.mkdir()
        if check:
            return probe("check", run)
        seed = probe("seed", run)
        cases = {key: dict(record, runs={}) for key, record in seed["cases"].items()}
        master = base / "seed"
        run.rename(master)
        sha = fingerprint(master)
        for mode in MODES:
            # 同路径还原项目与记忆库，确保由路径计算的项目标识不变。
            shutil.copytree(master, run)
            if fingerprint(run) != sha:
                raise RuntimeError("快照复制不一致")
            sample = probe(mode, run, seed["cases"])
            if sample["build"] != seed["build"]:
                raise RuntimeError("运行期间版本发生变化")
            for key, result in sample["cases"].items():
                result["snapshot_sha256"] = sha
                cases[key]["runs"][mode] = result
            run.rename(base / mode)
        return dict(version="M01.1", recorded_utc=datetime.now(timezone.utc).isoformat(),
                    snapshot_sha256=sha, build=seed["build"], cases=cases,
                    generation="unverified", rendered_ui="unverified", reviewer="06")


if __name__ == "__main__":
    cli = argparse.ArgumentParser()
    group = cli.add_mutually_exclusive_group()
    group.add_argument("--check", action="store_true")
    group.add_argument("--save", action="store_true")
    args = cli.parse_args()
    output = json.dumps(replay(args.check), ensure_ascii=False, indent=2, allow_nan=False)
    if args.save:
        REPORTS.mkdir(parents=True, exist_ok=True)
        path = REPORTS / datetime.now(timezone.utc).strftime("baseline-%Y%m%dT%H%M%S%fZ.json")
        with path.open("x", encoding="utf-8") as stream:
            stream.write(output + "\n")
        print(path.relative_to(WORK))
    else:
        print(output)
