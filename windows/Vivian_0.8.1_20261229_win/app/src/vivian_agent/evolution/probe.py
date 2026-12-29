"""
U2 可行性探针（V1–V5）：在写 M4 流水线之前，先证明"真实热替换"在技术上走得通。

所属层：领域层（evolution）。
上游调用者：`python -m vivian_agent.evolution.probe`、tests_ours。
下游依赖：raven.core.runtime（build_runtime / SwapCandidate / SwapCoordinator）、
          raven.core.provider_stack、raven.providers.factory、raven.config.*。

为什么先做这一步（u2-swap-mapping §5）：
  M4 的"晋升"必须是真的整代热替换，不能改指针冒充。而 SwapCoordinator 只换**活着的**
  RavenRuntime，SwapCandidate 里没有任何版本/路径概念 ⇒ 必须先验证：
     V1 子进程里能从零 build_runtime 并干净退出；
     V2 SwapCandidate / SwapCoordinator 的真实签名；
     V3 宿主进程内 begin→stage→take→release 的成功路径；
     V4 替换失败时旧代仍在（abort 语义）；
     V5 track() 对在途任务到底做了什么。
  V1–V4 任一失败 ⇒ M4 停下报告，不得继续写流水线。

本文件只做**观测与证明**：不写版本库、不改 current、不跑模型 turn。
"""

from __future__ import annotations

import asyncio
import inspect
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

# 探针只读这些 Raven 入口；写成函数内 import，避免"没装 raven 时整个包不能 import"。
def _raven_imports() -> dict[str, Any]:
    """延迟导入 raven 侧入口（探测目的：也顺带证明这些 import 路径存在）。"""
    from raven.config.raven import load_raven_config
    from raven.core.config_stack import load_runtime_config
    from raven.core.provider_stack import build_model_routing
    from raven.core.runtime import SwapCandidate, SwapCoordinator, build_runtime
    from raven.providers.factory import make_resolving_provider

    return {
        "load_raven_config": load_raven_config,
        "load_runtime_config": load_runtime_config,
        "build_model_routing": build_model_routing,
        "make_resolving_provider": make_resolving_provider,
        "SwapCandidate": SwapCandidate,
        "SwapCoordinator": SwapCoordinator,
        "build_runtime": build_runtime,
    }


def _python_exe() -> str:
    """当前解释器路径（子进程必须用它，PATH 上的 python 是商店别名会 ENOENT）。"""
    return sys.executable


def _workspace_root() -> Path:
    """工作区根（vivian_agent 包的父目录）。"""
    from vivian_agent.config import APP_ROOT
    return APP_ROOT


def build_generation() -> dict[str, Any]:
    """
    按生产序列构造"一代"运行时，返回构造物与摘要（**不启动服务**）。

    返回：
        {config, ec_config, provider, router, runtime, summary}

    为什么用与 gateway 相同的三步（provider → router → build_runtime）：
        u2 §2 的 D2 要求"用 Raven 现成入口构造"，照抄生产序列才能保证行为一致。
    """
    r = _raven_imports()
    config = r["load_runtime_config"](None, None)
    ec_config = r["load_raven_config"]()
    provider = r["make_resolving_provider"](
        config,
        config_supplier=lambda: r["load_runtime_config"](None, None),
        allow_unconfigured=True,
    )
    router, provider = r["build_model_routing"](config, provider)
    runtime = r["build_runtime"](config, ec_config, provider=provider, router=router)
    summary = {
        "config_model": getattr(getattr(config, "agents", None), "defaults", None).model
        if getattr(config, "agents", None) is not None
        else None,
        "runtime_type": type(runtime).__name__,
        "loop_type": type(runtime.loop).__name__,
        "backend": type(runtime.backend).__name__ if runtime.backend is not None else None,
        "provider_type": type(provider).__name__,
        "router_type": type(router).__name__,
    }
    return {
        "config": config,
        "ec_config": ec_config,
        "provider": provider,
        "router": router,
        "runtime": runtime,
        "summary": summary,
    }


def _v1_worker_main() -> int:
    """
    V1 的子进程体：从零构造一代 runtime，打印摘要后退出。

    返回：
        进程退出码（0 = 干净退出）。
    """
    generation = build_generation()
    print(json.dumps({"ok": True, "summary": generation["summary"]}, ensure_ascii=False))
    return 0


def probe_v1() -> dict[str, Any]:
    """
    V1：在**子进程**里 build_runtime，看是否退出码 0、无未捕获异常。

    返回：
        {probe, ok, exit_code, stdout, stderr_tail, summary}

    为什么用文件重定向而不是管道：
        本机沙箱禁止子进程开命名管道（M2 已实测 spawn EPERM），
        所以子进程的 stdout/stderr 落到文件，父进程读文件。
    """
    out_dir = _workspace_root() / ".m3-tmp" / "u2-probe"
    out_dir.mkdir(parents=True, exist_ok=True)
    out_file = out_dir / "v1.out.txt"
    err_file = out_dir / "v1.err.txt"
    with out_file.open("w", encoding="utf-8") as out, err_file.open("w", encoding="utf-8") as err:
        completed = subprocess.run(
            [_python_exe(), "-m", "vivian_agent.evolution.probe", "--v1-worker"],
            cwd=str(_workspace_root()),
            stdout=out,
            stderr=err,
            env=dict(os.environ),
            timeout=600,
            check=False,
        )
    stdout = out_file.read_text(encoding="utf-8", errors="replace").strip()
    stderr = err_file.read_text(encoding="utf-8", errors="replace").strip()
    summary = None
    for line in reversed(stdout.splitlines()):
        try:
            payload = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(payload, dict) and payload.get("ok"):
            summary = payload.get("summary")
            break
    return {
        "probe": "V1 build_runtime in a subprocess",
        "ok": completed.returncode == 0 and summary is not None,
        "exit_code": completed.returncode,
        "summary": summary,
        "stdout_tail": stdout.splitlines()[-1] if stdout else "",
        "stderr_tail": stderr.splitlines()[-3:],
    }


def probe_v2() -> dict[str, Any]:
    """
    V2：打印 SwapCandidate / SwapCoordinator / build_runtime 的真实签名。

    返回：
        {probe, ok, candidate_init, coordinator_init, build_runtime, candidate_fields}
    """
    r = _raven_imports()
    candidate = r["SwapCandidate"]
    fields = list(getattr(candidate, "__dataclass_fields__", {}).keys())
    signatures = {
        "candidate_init": str(inspect.signature(candidate.__init__)),
        "coordinator_init": str(inspect.signature(r["SwapCoordinator"].__init__)),
        "build_runtime": str(inspect.signature(r["build_runtime"])),
        "candidate_fields": fields,
    }
    return {
        "probe": "V2 real construction signatures",
        "ok": fields == ["config", "ec_config", "provider", "router", "runtime"],
        **signatures,
    }


def probe_v3() -> dict[str, Any]:
    """
    V3：宿主进程内 begin→stage→take→release 的成功路径。

    返回：
        {probe, ok, generation_before, generation_after, begin, took_candidate, in_flight_after}

    为什么先 release() 一次：
        SwapCoordinator 出生即处于 booting/in_flight（runtime.py:335-348），
        宿主第一代 wire 完、loop 启动前会 release() 清槽；之后才能 begin() 下一次替换。
    """
    r = _raven_imports()
    old = build_generation()
    candidate = build_generation()
    coordinator = r["SwapCoordinator"](min_interval_s=0.0)
    coordinator.release()  # 模拟"第一代已就位"
    generation_before = coordinator.generation
    refusal = coordinator.begin()
    coordinator.stage(
        r["SwapCandidate"](
            candidate["config"], candidate["ec_config"], candidate["provider"],
            candidate["router"], candidate["runtime"],
        )
    )
    took = coordinator.take()
    coordinator.release()
    return {
        "probe": "V3 begin -> stage -> take -> release",
        "ok": refusal is None and took is not None and coordinator.generation == generation_before + 1,
        "begin": refusal,
        "took_candidate": took is not None,
        "took_runtime_is_candidate": took is not None and took.runtime is candidate["runtime"],
        "generation_before": generation_before,
        "generation_after": coordinator.generation,
        "old_runtime_still_intact": old["runtime"] is not None,
        "in_flight_after": coordinator.in_flight,
    }


def probe_v4() -> dict[str, Any]:
    """
    V4：替换失败（构建阶段抛错）时，旧代仍在、槽位被还回。

    返回：
        {probe, ok, begin, build_error, generation, in_flight_after, old_still_usable}

    测试方法：故意让 build_runtime 收到 None provider（必然抛错），
    在 except 里调用 abort()，然后检查：generation 没涨、in_flight 已释放、
    旧 runtime 对象仍然可访问（本探针不跑模型 turn，避免产生真实调用成本）。
    """
    import types

    r = _raven_imports()
    old = build_generation()
    coordinator = r["SwapCoordinator"](min_interval_s=0.0)
    coordinator.release()
    generation_before = coordinator.generation
    refusal = coordinator.begin()
    build_error = None
    try:
        # 故意给一个坏配置：ec_config 缺属性 ⇒ build_runtime 在装配期必然抛错。
        # （实测发现 build_runtime(provider=None) 并不会抛错，所以不能用它充当失败用例。）
        r["build_runtime"](old["config"], types.SimpleNamespace(), provider=old["provider"])
    except Exception as error:  # noqa: BLE001 - 探针就是要抓住构建失败
        build_error = f"{type(error).__name__}: {error}"
        coordinator.abort()
    old_usable = old["runtime"].loop is not None
    # 失败之后槽位必须还能正常占用一次（证明 abort 真把槽还回来了，宿主不会卡死）。
    second_begin = coordinator.begin()
    if second_begin is None:
        coordinator.abort()
    return {
        "probe": "V4 failed rebuild keeps the old generation",
        "ok": refusal is None and build_error is not None
        and coordinator.generation == generation_before
        and coordinator.in_flight is False
        and old_usable
        and second_begin is None,
        "begin": refusal,
        "build_error": build_error,
        "generation": coordinator.generation,
        "in_flight_after": coordinator.in_flight,
        "old_still_usable": old_usable,
        "slot_reusable_after_abort": second_begin is None,
    }


def probe_v5() -> dict[str, Any]:
    """
    V5：track() 对在途任务做了什么。

    返回：
        {probe, ok, tracked, task_finished_after_swap, task_cancelled, note}

    结论（实测给出，不预设）：track() 只把 task 收进一个 set 持有引用；
    它**不会**取消在途任务。真正取消在途 turn 的是 gateway 的 _unbind_generation()。
    ⇒ M4 宿主必须自己实现"等 drain 或显式取消"，不能指望 coordinator 代劳。
    """

    async def scenario() -> dict[str, Any]:
        """建一个在途任务 → track → 做一次 swap → 观察任务是否还活着。"""
        r = _raven_imports()
        coordinator = r["SwapCoordinator"](min_interval_s=0.0)
        coordinator.release()
        finished = {"value": False}

        async def in_flight() -> None:
            """模拟一个在途会话：只等一小会儿就结束。"""
            await asyncio.sleep(0.05)
            finished["value"] = True

        task = asyncio.create_task(in_flight())
        coordinator.track(task)
        coordinator.begin()
        await asyncio.sleep(0)
        took = coordinator.take()
        coordinator.release()
        await task
        return {
            "tracked": True,
            "task_finished_after_swap": finished["value"],
            "task_cancelled": task.cancelled(),
            "swap_took": took,
        }

    result = asyncio.run(scenario())
    return {
        "probe": "V5 track() behaviour with an in-flight task",
        "ok": result["task_finished_after_swap"] is True and result["task_cancelled"] is False,
        **result,
        "take_without_stage": result["swap_took"] is None,
        "note": "track() 只持有引用、不取消；take() 在无 stage 时返回 None；取消在途 turn 是 gateway 的 _unbind_generation 的职责",
    }


def run_all() -> dict[str, Any]:
    """依次跑 V1–V5，返回汇总（V1–V4 全过才算 gate 通过）。"""
    results = [probe_v1(), probe_v2(), probe_v3(), probe_v4(), probe_v5()]
    gate = all(item["ok"] for item in results if item["probe"][:2] in {"V1", "V2", "V3", "V4"})
    return {
        "summary": "U2 可行性验证 V1–V5",
        "gate_v1_v4_passed": gate,
        "results": results,
    }


def main(argv: list[str] | None = None) -> int:
    """入口：`--v1-worker` 跑子进程体；否则跑全部探针并打印 JSON。"""
    args = list(sys.argv[1:] if argv is None else argv)
    if "--v1-worker" in args:
        return _v1_worker_main()
    report = run_all()
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["gate_v1_v4_passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())