"""
evolution 命令行：发现 / 评估 / 晋升 / 宿主 / U2 探针（`python -m vivian_agent evolution ...`）。

所属层：cli（只做参数解析与打印，不含业务逻辑）。
上游调用者：vivian_agent.__main__。
下游依赖：evolution.budget / discovery / evaluate / promote、versioning.*。
"""

from __future__ import annotations

import argparse
from vivian_agent.config import HOST_URL, DEFAULT_HOST_PORT, APP_ROOT
import json
import sys
from pathlib import Path
from typing import Any, Sequence

from vivian_agent.evolution import budget, discovery, evaluate, promote
from vivian_agent.evolution.probe import run_all as run_u2_probe
from vivian_agent.versioning import materialize, store, versions
from vivian_agent.cli.approval_cli import CliApprovalGate


def _paths() -> tuple[Path, Path]:
    """缺省 store / managed（与 versioning CLI 一致）。"""
    package_dir = Path(__file__).resolve().parent.parent
    workspace = APP_ROOT
    return workspace / ".fusion-store", package_dir


def _emit(payload: Any, pretty: bool) -> int:
    """统一输出 JSON，返回 0。"""
    print(json.dumps(payload, ensure_ascii=False, indent=2 if pretty else None))
    return 0


def _build_parser() -> argparse.ArgumentParser:
    """构造 evolution 子命令解析器。"""
    default_store, default_managed = _paths()
    parser = argparse.ArgumentParser(prog="python -m vivian_agent evolution")
    parser.add_argument("--store", default=str(default_store))
    parser.add_argument("--managed", default=str(default_managed))
    parser.add_argument("--pretty", action="store_true")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("probe-u2", help="跑 V1-V5 可行性验证")

    disc = sub.add_parser("discover", help="多源发现一轮（预算从 --config 读）")
    disc.add_argument("--config", default=str(Path(default_store).parent / ".m4" / "config.json"))
    disc.add_argument("--out", default=str(Path(default_store).parent / ".m4"))

    ev = sub.add_parser("evaluate", help="候选 vs 亲本，判 >=")
    ev.add_argument("--parent", required=True)
    ev.add_argument("--candidate", required=True)
    ev.add_argument("--workdir", default=str(Path(default_store).parent / ".m4" / "eval"))

    pr = sub.add_parser("promote", help="经宿主真实替换后写 current")
    pr.add_argument("--id", required=True)
    pr.add_argument("--host", default=HOST_URL)
    pr.add_argument("--yes", action="store_true", help="仅自动化用；生产不要加")

    sub.add_parser("host", help="在前台起运行时宿主（Ctrl+C 停）").add_argument("--port", type=int, default=DEFAULT_HOST_PORT)

    vc = sub.add_parser("versioned-config", help="把当前 home 的配置脱敏写进版本")
    vc.add_argument("--id", required=True)
    vc.add_argument("--home-config", default=None)

    mat = sub.add_parser("materialize", help="把版本落成独立目录（M4 隔离试跑用）")
    mat.add_argument("--id", required=True)
    mat.add_argument("--to", required=True)
    mat.add_argument("--force", action="store_true")

    bs = sub.add_parser("bootstrap", help="M4 首次运行：给真实版本库建第一张快照并写 current（U2 §6）")
    bs.add_argument("--baseline", default="0001-baseline")

    sub.add_parser("list", help="列版本")
    return parser


def _layout(args: argparse.Namespace) -> store.StoreLayout:
    """把参数变成 StoreLayout。"""
    return store.StoreLayout(root=Path(args.store), managed=Path(args.managed))


def _bootstrap(layout: store.StoreLayout, baseline: str) -> dict[str, Any]:
    """
    M4 首次运行的引导步骤（U2 §6 明确要求）：
      1) 给受管树拍第一张整体快照（回滚路径需要它）；
      2) 把 current 写成基线版本（真实版本库此前为空，M4 首次写入）；
      3) 记一条账本（actor=user，evidence 标 bootstrap）。

    参数：
        layout: 版本库。
        baseline: 作为当前版本的基线 id。

    返回：
        {ok, bootstrap, snapshot, current}。
    """
    from vivian_agent.versioning import ledger as ledger_module
    from vivian_agent.versioning import snapshots

    if store.read_manifest(layout, baseline) is None:
        return {"ok": False, "error": f"基线版本不存在: {baseline}"}
    existing = store.read_current(layout)
    if existing is not None:
        return {"ok": True, "already": True, "current": existing}
    snap = snapshots.take_snapshot(layout, label="m4-bootstrap", actor="user")
    store.write_current(layout, baseline)
    ledger_module.append_entry(
        layout.ledger_file,
        action="activate-version",
        actor="user",
        target_version=baseline,
        files=[],
        evidence={"bootstrap": True, "snapshot": snap.stamp, "note": "U2 §6: M4 首次写入 current"},
    )
    return {"ok": True, "bootstrap": True, "snapshot": snap.stamp, "current": baseline}


def main(argv: Sequence[str] | None = None) -> int:
    """CLI 主入口：解析 → 调领域函数 → 打印 JSON。"""
    args = _build_parser().parse_args(list(argv) if argv is not None else None)
    layout = _layout(args)
    command = args.command

    if command == "probe-u2":
        return _emit(run_u2_probe(), args.pretty)
    if command == "discuss":  # 防御性：未知命令走 argparse
        return 2
    if command == "discover":
        config = json.loads(Path(args.config).read_text(encoding="utf-8"))
        report = discovery.discover(budget.load_limits(Path(args.config)), out_dir=Path(args.out), config=config)
        return _emit(
            {k: report[k] for k in (
                "started_at", "finished_at", "shallow_mode", "github_token_used",
                "stopped_by_budget", "sources", "sources_skipped", "deep_extracted",
                "accepted_count", "errors", "budget",
            )},
            args.pretty,
        )
    if command == "evaluate":
        result = evaluate.evaluate(layout, args.parent, args.candidate, Path(args.workdir))
        return _emit({"gate": result["gate"], "parent_metrics": result["parent"]["metrics"], "candidate_metrics": result["candidate"]["metrics"]}, args.pretty)
    if command == "promote":
        gate = CliApprovalGate(assume_yes=bool(args.yes))
        try:
            result = promote.promote(layout, args.id, host_url=args.host, gate=gate)
        except Exception as error:  # noqa: BLE001 - 失败要能看懂，而不是只抛栈
            return _emit({"ok": False, "error": f"{type(error).__name__}: {error}", "current": store.read_current(layout)}, args.pretty) or 1
        return _emit(result, args.pretty)
    if command == "host":
        from vivian_agent.runtime_host import serve

        serve(args.port)
        return 0
    if command == "versioned-config":
        home = Path(args.home_config) if args.home_config else Path(args.store).parent / "raven" / ".raven-home" / "config.json"
        result = promote.write_versioned_config(layout, args.id, home)
        return _emit(result, args.pretty)
    if command == "materialize":
        result = materialize.materialize_version(layout, args.id, Path(args.to), force=bool(args.force))
        return _emit(result, args.pretty)
    if command == "bootstrap":
        return _emit(_bootstrap(layout, args.baseline), args.pretty)
    if command == "list":
        return _emit({"current": store.read_current(layout), "versions": [v.to_dict() for v in versions.list_versions(layout)]}, args.pretty)
    return 2


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
