"""
版本化范围：决定「受管树里哪些文件进版本」。

所属层：领域层（versioning）。
上游调用者：`store.create_version`、`verify`、`selfcheck`。
下游依赖：`shared.hashing`、`vivian_agent.shared.errors`。

为什么单独一个文件：CODE-STANDARD R3（一个文件一个「名词」）。
「范围」是一个会反复被问到的概念（契约 §0），把它集中在一处，
就不会出现「快照收进来的文件」和「创建版本收进来的文件」两套规则。
"""

from __future__ import annotations

from pathlib import Path

from vivian_agent.shared.errors import FusionError

# 这些**目录名**出现在路径任意一段就整段跳过（运行产物 / 密钥 / 上游代码）。
EXCLUDED_DIR_NAMES: frozenset[str] = frozenset({
    "__pycache__",
    ".pytest_cache",
    "node_modules",
    ".git",
    ".venv",
    ".raven-home",
    ".m2-tmp",
    ".m2-run",
    ".m25-run",
    ".m3-tmp",
    ".run-tmp",
    ".dsh-mount-home",
    ".fusion-store",
    "raven",  # 上游副本有自己的 git，不属于「我们的版本」
})

# 这些**后缀**直接跳过（编译产物）。
EXCLUDED_SUFFIXES: frozenset[str] = frozenset({".pyc", ".pyo"})


class ManagedRootMissing(FusionError):
    """受管树根不存在 ⇒ 无法版本化（配置错误，必须让人知道）。"""


def is_tracked(relative_posix: str) -> bool:
    """
    判断一个相对 POSIX 路径是否属于版本化范围（契约 §0）。

    参数：
        relative_posix: 相对受管树根的 POSIX 路径，例如 `versioning/store.py`。

    返回：
        True = 进版本；False = 永不进版本。
    """
    parts = relative_posix.split("/")
    if any(part in EXCLUDED_DIR_NAMES for part in parts[:-1]):
        return False
    if parts[-1] in EXCLUDED_DIR_NAMES:  # 目录名恰好等于被排除项时不可能是普通文件
        return False
    return not any(relative_posix.endswith(suffix) for suffix in EXCLUDED_SUFFIXES)


def list_tracked(root: Path) -> list[str]:
    """
    列出受管树下所有**该进版本**的文件（POSIX 相对路径，已排序）。

    参数：
        root: 受管树根目录。

    返回：
        排序后的相对路径列表（空树返回 []）。

    异常：
        ManagedRootMissing: 根目录不存在。

    为什么不用 rglob 一把梭：
        必须显式跳过 `__pycache__` 之类的目录；而且只收 is_file()、不跟随符号链接 ——
        否则一个 junction 就能把整棵外部树炸进版本里（契约 §0）。
    """
    if not root.is_dir():
        raise ManagedRootMissing(f"受管树根不存在: {root}")
    found: list[str] = []
    _walk(root, root, found)
    return sorted(found)


def _walk(root: Path, current: Path, found: list[str]) -> None:
    """
    递归遍历（私有）：把通过的普通文件相对路径塞进 found。

    参数：
        root: 受管树根（用来算相对路径）。
        current: 当前目录。
        found: 收集结果的列表（原地追加）。
    """
    for entry in current.iterdir():
        if entry.name in EXCLUDED_DIR_NAMES:
            continue
        if entry.is_dir() and not entry.is_symlink():
            _walk(root, entry, found)
            continue
        if not entry.is_file():
            continue
        relative = entry.relative_to(root).as_posix()
        if is_tracked(relative):
            found.append(relative)
