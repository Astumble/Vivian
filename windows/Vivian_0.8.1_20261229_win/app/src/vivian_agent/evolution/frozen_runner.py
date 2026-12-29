"""
冻结的固定测试集（M4 评估门禁用）——**由评估方持有**的独立 runner。

所属层：领域层（evolution）。
上游调用者：evaluate.py（通过子进程 `python -m vivian_agent.evolution.frozen` 在目标树里跑）。
下游依赖：vivian_agent.versioning（本模块只调用已冻结的 M3 契约行为）。

为什么由评估方持有（而不是放进被评估的树）：
  门禁要判"候选不劣于亲本"，前提是两边跑**同一套且候选改不到**的测试。
  如果检查文件放进被评估的树，候选就能改测试来骗过门禁。所以本 runner 在评估方的树里，
  启动时把**目标树**插到 sys.path 最前面，用目标树的 versioning 代码跑检查。

安全：只用临时目录 + 本地文件读写，不联网、不 subprocess、不执行第三方代码。
"""

from __future__ import annotations

import json
import sys

# 冻结版本号：改动检查集合时必须升这个号，并写进报告的 frozen_set_version。
FROZEN_SET_VERSION = "frozen-1"

# 检查名（顺序即报告顺序）。
CHECKS: tuple[str, ...] = (
    "contract-roundtrip",
    "current-single-line",
    "scope-excludes-runtime",
    "rollback-precise",
)


_RUN_ROOT: "object | None" = None


def _workdir() -> "object":
    """本次运行的隔离根目录（工作区根/.m4/frozen/run-<uuid>，跑完删除）。"""
    from pathlib import Path

    base = Path(__file__).resolve().parent.parent.parent
    root = (base.parent if base.name == "src" else base) / ".m4" / "frozen"
    root.mkdir(parents=True, exist_ok=True)
    return root


def _run_dir(name: str) -> "object":
    """
    本次运行中某个检查专用的目录（保证可重复：每次都是全新目录）。

    参数：
        name: 检查名（同时作为子目录名）。

    返回：
        Path（父目录已建好，由调用方按需创建）。
    """
    if _RUN_ROOT is None:
        raise RuntimeError("_RUN_ROOT 未初始化")
    target = _RUN_ROOT / name
    return target


def check_contract_roundtrip() -> bool:
    """契约往返：Manifest / FileRecord 序列化再反序列化必须完全相等。"""
    from vivian_agent.versioning.contract import FileRecord, Manifest

    record = FileRecord(path="a.py", sha256="0" * 64, bytes=1, blob="0" * 64)
    manifest = Manifest(
        id="x", source="baseline", parent=None, createdAt="t", contentHash="1" * 64,
        fileCount=1, files=(record,), tests=None, pinned=False, note=None,
    )
    return FileRecord.from_dict(record.to_dict()) == record and Manifest.from_dict(manifest.to_dict()) == manifest


def check_current_single_line() -> bool:
    """唯一生效点：恰好 <id>\\n、无 BOM。"""
    from vivian_agent.versioning import store

    base = _run_dir("current-check")
    layout = store.StoreLayout(root=base / "store", managed=base / "managed")
    layout.managed.mkdir(parents=True, exist_ok=True)
    store.ensure_layout(layout)
    store.write_current(layout, "0001-baseline")
    raw = layout.current_file.read_bytes()
    return raw == b"0001-baseline\n" and not raw.startswith(b"\xef\xbb\xbf")


def check_scope_excludes_runtime() -> bool:
    """版本化范围：__pycache__ / .venv 不得进版本。"""
    from vivian_agent.versioning.scope import list_tracked

    base = _run_dir("scope-check")
    managed = base / "managed"
    (managed / "__pycache__").mkdir(parents=True, exist_ok=True)
    (managed / "__pycache__" / "x.pyc").write_bytes(b"junk")
    (managed / ".venv").mkdir(exist_ok=True)
    (managed / "keep.py").write_text("X = 1\n", encoding="utf-8")
    return list_tracked(managed) == ["keep.py"]


def check_rollback_precise() -> bool:
    """单次精确回滚：只还原该条目碰过的文件，兄弟文件哈希不变。"""
    from vivian_agent.shared.hashing import sha256_file
    from vivian_agent.versioning import ledger, rollback, snapshots, store, versions

    base = _run_dir("rollback-check")
    layout = store.StoreLayout(root=base / "store", managed=base / "managed")
    layout.managed.mkdir(parents=True, exist_ok=True)
    (layout.managed / "a.py").write_text("A = 1\n", encoding="utf-8")
    (layout.managed / "b.py").write_text("B = 1\n", encoding="utf-8")
    store.ensure_layout(layout)
    versions.create_version(layout, "0001-baseline")
    store.write_current(layout, "0001-baseline")
    snapshots.take_snapshot(layout)
    before_a = sha256_file(layout.managed / "a.py")
    before_b = sha256_file(layout.managed / "b.py")
    (layout.managed / "a.py").write_text("A = 999\n", encoding="utf-8")
    after_a = sha256_file(layout.managed / "a.py")
    entry = ledger.append_entry(
        layout.ledger_file, action="edit-file",
        files=[{"path": "a.py", "before_sha256": before_a, "after_sha256": after_a}],
    )
    result = rollback.revert_entry(layout, entry.entry_id)
    return (
        result.get("ok") is True
        and sha256_file(layout.managed / "a.py") == before_a
        and sha256_file(layout.managed / "b.py") == before_b
    )


_CHECK_FUNCS = {
    "contract-roundtrip": check_contract_roundtrip,
    "current-single-line": check_current_single_line,
    "scope-excludes-runtime": check_scope_excludes_runtime,
    "rollback-precise": check_rollback_precise,
}


def run_checks() -> dict[str, object]:
    """
    跑全部冻结检查，返回 {frozen_set_version, checks, passed, total}。

    返回：
        metrics 字典（evaluate.py 拿它和亲本比）。
    """
    global _RUN_ROOT
    import shutil
    import uuid

    _RUN_ROOT = _workdir() / f"run-{uuid.uuid4().hex[:10]}"
    _RUN_ROOT.mkdir(parents=True, exist_ok=True)
    results: dict[str, bool] = {}
    try:
        for name in CHECKS:
            try:
                results[name] = bool(_CHECK_FUNCS[name]())
            except Exception:  # noqa: BLE001 - 单检查异常算失败，不中断整套
                results[name] = False
    finally:
        shutil.rmtree(_RUN_ROOT, ignore_errors=True)
    return {
        "frozen_set_version": FROZEN_SET_VERSION,
        "checks": results,
        "passed": sum(1 for value in results.values() if value),
        "total": len(CHECKS),
    }


def main(argv: list[str]) -> int:
    """
    入口：第 1 个参数是**目标树的父目录**（里面应有 vivian_agent/ 包）。

    参数：
        argv: [目标树父目录]

    返回：
        退出码 0。

    关键：先把目标树插到 sys.path[0]，再 import vivian_agent ⇒ 跑的是候选/亲本的代码，
    而检查逻辑本身来自评估方（候选改不到）。
    """
    import json
    import sys
    from pathlib import Path

    if len(argv) < 2:
        print(json.dumps({"error": "usage: frozen_runner.py <tree-parent>"}))
        return 2
    target = str(Path(argv[1]).resolve())
    sys.path.insert(0, target)
    metrics = run_checks()
    metrics["tree"] = target
    print(json.dumps(metrics, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))