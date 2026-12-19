"""
版本档案层的命令行入口（`python -m vivian_agent versioning <cmd>`）。

所属层：cli。
上游调用者：`vivian_agent.__main__`。
下游依赖：`vivian_agent.versioning` 各模块。**这里不含业务逻辑**，只做参数解析与输出。

设计取舍：
  所有命令默认输出 **JSON**（便于把原始输出贴进验收报告），人类阅读可加 `--pretty`。
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Sequence

from vivian_agent.versioning import (
    activate,
    ledger,
    materialize,
    rollback,
    snapshots,
    store,
    verify,
    versions,
)
from vivian_agent.cli.approval_cli import CliApprovalGate
from vivian_agent.versioning.selfcheck import SelfCheck, probe_swap_coordinator


def _default_paths() -> tuple[Path, Path]:
    """缺省 store / managed：工作区根下 `.fusion-store` 与 `vivian_agent/` 包目录。"""
    package_dir = Path(__file__).resolve().parent.parent  # …/vivian_agent
    from vivian_agent.config import APP_ROOT
    workspace = APP_ROOT  # …/vivian-agent
    return workspace / ".fusion-store", package_dir


def _build_parser() -> argparse.ArgumentParser:
    """构造参数解析器（每个子命令对应一个领域动作）。"""
    default_store, default_managed = _default_paths()
    parser = argparse.ArgumentParser(prog="python -m vivian_agent versioning")
    parser.add_argument("--store", default=str(default_store), help="版本库根（默认 %(default)s）")
    parser.add_argument("--managed", default=str(default_managed), help="受管树根（默认 %(default)s）")
    parser.add_argument("--pretty", action="store_true", help="缩进输出 JSON")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("list", help="列出全部版本")
    sub.add_parser("snapshots", help="列出全部快照")

    create = sub.add_parser("create", help="把受管树当前状态归档成新版本")
    create.add_argument("--id", required=True)
    create.add_argument("--source", default="agent-candidate")
    create.add_argument("--parent", default=None)
    create.add_argument("--note", default=None)
    create.add_argument("--tests", default=None, help="测试结果 JSON 字符串")
    create.add_argument("--pinned", action="store_true")

    snap = sub.add_parser("snapshot", help="对受管树拍整体快照")
    snap.add_argument("--label", default=None)

    ver = sub.add_parser("verify", help="校验版本存档 / 受管树 / 回滚路径")
    ver.add_argument("--version", default=None)
    ver.add_argument("--tree", action="store_true", help="额外比对受管树与该版本")

    revert = sub.add_parser("rollback-entry", help="按账本条目单次精确回滚")
    revert.add_argument("--entry-id", required=True)
    revert.add_argument("--dry-run", action="store_true")

    whole = sub.add_parser("rollback-whole", help="按快照整体回滚（清除快照外的受管文件）")
    whole.add_argument("--stamp", required=True)
    whole.add_argument("--no-purge", action="store_true")

    delete = sub.add_parser("delete", help="删除一个版本（归档而非销毁）")
    delete.add_argument("--id", required=True)

    pin = sub.add_parser("pin", help="设置 / 取消 pin 保护")
    pin.add_argument("--id", required=True)
    pin.add_argument("--unpin", action="store_true")

    mate = sub.add_parser("materialize", help="把某版本落成独立目录（M4 实验分支隔离试跑用）")
    mate.add_argument("--id", required=True, help="要落盘的版本 id")
    mate.add_argument("--to", required=True, help="目标空目录（或不存在）")
    mate.add_argument("--force", action="store_true", help="只覆盖本层以前生成的目录")

    act = sub.add_parser("activate", help="启用一个版本（必须人工确认 + 真实替换）")
    act.add_argument("--id", required=True)
    act.add_argument("--yes", action="store_true", help="仅 selfcheck/自动化用；生产不要加")

    sub.add_parser("selfcheck", help="端到端自检（产出验收证据）")
    sub.add_parser("probe-swap", help="核对真实 SwapCoordinator 接口")
    return parser


def _layout(args: argparse.Namespace) -> store.StoreLayout:
    """把 CLI 参数变成 `StoreLayout`。"""
    return store.StoreLayout(root=Path(args.store), managed=Path(args.managed))


def _emit(payload: Any, pretty: bool) -> int:
    """统一输出：JSON（pretty 可选），成功返回 0。"""
    print(json.dumps(payload, ensure_ascii=False, indent=2 if pretty else None))
    return 0


def _activate(layout: store.StoreLayout, args: argparse.Namespace) -> dict[str, Any]:
    """执行启用；把失败原因也作为结构化输出返回（而不是只抛栈）。"""
    gate = CliApprovalGate(assume_yes=bool(args.yes))
    swapper = activate.SwapCoordinatorSwapper()
    try:
        return {"ok": True, **activate.activate_version(layout, args.id, gate=gate, swapper=swapper)}
    except Exception as error:  # 门禁/替换/校验失败都要让人看懂
        return {"ok": False, "error": f"{type(error).__name__}: {error}", "current": store.read_current(layout)}



def _verify(layout, args) -> int:
    version_id = args.version or store.read_current(layout)
    payload: dict[str, Any] = {"rollbackPath": verify.rollback_path_checks(layout)}
    if version_id:
        payload["version"] = version_id
        payload["archiveProblems"] = verify.verify_version(layout, version_id)
        if args.tree:
            payload["treeProblems"] = verify.verify_tree_against_version(layout, version_id)
    return _emit(payload, args.pretty)


def main(argv: Sequence[str] | None = None) -> int:
    """CLI 主入口：解析参数 → 调领域函数 → 打印 JSON。"""
    args = _build_parser().parse_args(list(argv) if argv is not None else None)
    layout = _layout(args)
    command = args.command

    if command == "list":
        return _emit({
            "current": store.read_current(layout),
            "versions": [item.to_dict() for item in versions.list_versions(layout)],
        }, args.pretty)
    if command == "snapshots":
        return _emit({"snapshots": [item.to_dict() for item in snapshots.list_snapshots(layout)]}, args.pretty)
    if command == "create":
        tests = json.loads(args.tests) if args.tests else None
        manifest = versions.create_version(
            layout, args.id, source=args.source, parent=args.parent,
            note=args.note, tests=tests, pinned=args.pinned,
        )
        return _emit({"ok": True, "manifest": manifest.to_dict()}, args.pretty)
    if command == "snapshot":
        info = snapshots.take_snapshot(layout, label=args.label)
        return _emit({"ok": True, "snapshot": info.to_dict()}, args.pretty)
    if command == "verify":
        return _verify(layout, args)
    if command == "rollback-entry":
        return _emit(rollback.revert_entry(layout, args.entry_id, dry_run=args.dry_run), args.pretty)
    if command == "rollback-whole":
        result = rollback.restore_snapshot(layout, args.stamp, purge_extras=not args.no_purge)
        return _emit({
            "ok": result.ok, "stamp": result.stamp, "restored": result.restored,
            "purged": list(result.purged), "mismatches": list(result.mismatches),
        }, args.pretty)
    if command == "delete":
        manifest = versions.delete_version(layout, args.id)
        return _emit({"ok": True, "deleted": manifest.id, "blobsRetained": True}, args.pretty)
    if command == "pin":
        manifest = versions.set_pinned(layout, args.id, not args.unpin)
        return _emit({"ok": True, "id": manifest.id, "pinned": manifest.pinned}, args.pretty)
    if command == "materialize":
        result = materialize.materialize_version(
            layout, args.id, Path(args.to), force=bool(args.force)
        )
        return _emit(result, args.pretty)
    if command == "activate":
        return _emit(_activate(layout, args), args.pretty)
    if command == "selfcheck":
        scenario = SelfCheck()
        try:
            return _emit(scenario.run(), args.pretty)
        finally:
            scenario.cleanup()
    if command == "probe-swap":
        return _emit(probe_swap_coordinator(), args.pretty)
    return 2


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
