"""
评估门禁：候选 vs **亲本**（不是 vanilla），判定 **>=**（不劣于，不是更优）。

所属层：领域层（evolution）。
上游调用者：cli、promote.py（晋升前必须先过门禁）。
下游依赖：versioning.materialize（把版本落成树）、frozen.py（冻结测试集）。

为什么对照臂必须是亲本：
  亲本才是"现在的自己"；跟 vanilla（原始 Raven）比，会把"本来就已经有的能力"算成候选的功劳。

为什么判 >= 而不是 >：
  接受"M4 第一阶段：候选没有变差"的改进（例如文档/结构整理），否则门禁会拒绝所有非性能改动。
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

from vivian_agent.versioning import materialize, store

FROZEN_SET_VERSION = "frozen-1"
# 冻结测试集的 runner 由**评估方**持有（候选改不到它）；见 frozen_runner.py 的说明。
RUNNER_PATH = Path(__file__).resolve().parent / "frozen_runner.py"


def _run_tree(code_parent: Path, tag: str) -> dict[str, Any]:
    """
    在一个**已落盘的树**里跑冻结测试集（子进程 + PYTHONPATH 指向包父目录）。

    参数：
        code_parent: 包含 vivian_agent/ 包的目录（materialize 把版本内容落到 code_parent/vivian_agent）。
        tag: 日志标签（区分 parent / candidate）。

    返回：
        {ok, metrics, stdout_tail, stderr_tail, exit_code}。

    为什么用子进程 + 文件重定向：
        ① 必须跑"那棵树自己的代码"，不能在当前进程 import 覆盖；
        ② 本机沙箱禁止管道 spawn ⇒ 子进程输出落文件，父进程读文件。
    """
    out_dir = code_parent / "_logs"
    out_dir.mkdir(parents=True, exist_ok=True)
    out_file = out_dir / f"{tag}.out.txt"
    err_file = out_dir / f"{tag}.err.txt"
    env = dict(os.environ)
    env["PYTHONPATH"] = str(code_parent)
    env["PYTHONUTF8"] = "1"
    with out_file.open("w", encoding="utf-8") as out, err_file.open("w", encoding="utf-8") as err:
        completed = subprocess.run(
            [sys.executable, str(RUNNER_PATH), str(code_parent)],
            cwd=str(code_parent), env=env, stdout=out, stderr=err, timeout=300, check=False,
        )
    stdout = out_file.read_text(encoding="utf-8", errors="replace").strip()
    stderr = err_file.read_text(encoding="utf-8", errors="replace").strip()
    metrics = None
    for line in reversed(stdout.splitlines()):
        try:
            payload = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(payload, dict) and "checks" in payload:
            metrics = payload
            break
    return {
        "ok": completed.returncode == 0 and metrics is not None,
        "exit_code": completed.returncode,
        "metrics": metrics,
        "stdout_tail": stdout.splitlines()[-1] if stdout else "",
        "stderr_tail": stderr.splitlines()[-3:],
    }


def evaluate(
    layout: store.StoreLayout,
    parent_version: str,
    candidate_version: str,
    workdir: Path,
) -> dict[str, Any]:
    """
    把亲本与候选各落成一棵树，跑同一套冻结测试，按 >= 判门禁。

    参数：
        layout: 版本库（M3 StoreLayout）。
        parent_version: 对照臂（亲本版本 id）。
        candidate_version: 候选版本 id。
        workdir: 实验根目录（两条树分别落 parent/ 与 candidate/）。

    返回：
        {frozen_set_version, parent, candidate, gate: {passed, rationale, regressions}}。

    异常：
        不抛：单侧跑不起来也返回带 ok:false 的结构，由调用方决定。
    """
    workdir.mkdir(parents=True, exist_ok=True)
    # 每个实验体一个父目录，版本内容落到 <父目录>/vivian_agent，这样 -m vivian_agent.x 能解析。
    parent_parent = workdir / "parent"
    candidate_parent = workdir / "candidate"
    for parent_dir in (parent_parent, candidate_parent):
        if parent_dir.exists():
            import shutil

            shutil.rmtree(parent_dir, ignore_errors=True)
        parent_dir.mkdir(parents=True, exist_ok=True)
    materialized_parent = materialize.materialize_version(layout, parent_version, parent_parent / "vivian_agent")
    materialized_candidate = materialize.materialize_version(layout, candidate_version, candidate_parent / "vivian_agent")
    parent_run = _run_tree(parent_parent, "parent")
    candidate_run = _run_tree(candidate_parent, "candidate")
    gate = compare(
        parent_run["metrics"], candidate_run["metrics"],
        parent_hash=str(materialized_parent.get("contentHash") or ""),
        candidate_hash=str(materialized_candidate.get("contentHash") or ""),
    )
    return {
        "frozen_set_version": FROZEN_SET_VERSION,
        "parent_version": parent_version,
        "candidate_version": candidate_version,
        "parent": parent_run,
        "candidate": candidate_run,
        "gate": gate,
    }


def compare(
    parent_metrics: dict[str, Any] | None,
    candidate_metrics: dict[str, Any] | None,
    *,
    parent_hash: str = "",
    candidate_hash: str = "",
) -> dict[str, Any]:
    """
    门禁判定本身（纯函数，便于单测）：**passed = candidate.passed >= parent.passed**。

    参数：
        parent_metrics: 亲本的冻结测试结果（None = 没跑起来）。
        candidate_metrics: 候选的冻结测试结果。
        parent_hash / candidate_hash: 两棵树的内容哈希（写进证据）。

    返回：
        {passed, rationale, regressions, parent_hash, candidate_hash}。

    为什么把"判定"抽成纯函数：
        判定逻辑是验收的核心，必须能脱离文件系统单测（见 tests_ours）。
    """
    if not parent_metrics or not candidate_metrics:
        return {
            "passed": False,
            "rationale": "亲本或候选的冻结测试没跑起来（无法比较）",
            "regressions": [],
            "parent_hash": parent_hash,
            "candidate_hash": candidate_hash,
        }
    parent_passed = int(parent_metrics.get("passed") or 0)
    candidate_passed = int(candidate_metrics.get("passed") or 0)
    parent_checks = parent_metrics.get("checks") or {}
    candidate_checks = candidate_metrics.get("checks") or {}
    regressions = [
        name for name, ok in parent_checks.items()
        if ok and candidate_checks.get(name) is False
    ]
    passed = candidate_passed >= parent_passed
    if passed and not regressions:
        rationale = f"候选 {candidate_passed}/{candidate_metrics.get('total')} >= 亲本 {parent_passed}/{parent_metrics.get('total')}，无回退"
    elif passed:
        rationale = f"总数达标（{candidate_passed} >= {parent_passed}），但有个别检查回退: {regressions}"
    else:
        rationale = f"候选 {candidate_passed} < 亲本 {parent_passed} ⇒ 拒绝"
    return {
        "passed": passed,
        "rationale": rationale,
        "regressions": regressions,
        "parent_passed": parent_passed,
        "candidate_passed": candidate_passed,
        "parent_hash": parent_hash,
        "candidate_hash": candidate_hash,
    }
