"""
`python -m vivian_agent` 的入口：把子命令转发到 CLI 层。

所属层：最顶层（只有分发行，没有逻辑）。
"""

from __future__ import annotations

import sys

from vivian_agent.cli.versioning_cli import main as versioning_main


def main(argv: list[str] | None = None) -> int:
    """按第一个参数选择子命令树（目前只有 `versioning`）。"""
    arguments = list(argv if argv is not None else sys.argv[1:])
    if arguments and arguments[0] == "versioning":
        return versioning_main(arguments[1:])
    if arguments and arguments[0] == "evolution":
        from vivian_agent.cli.evolution_cli import main as evolution_main

        return evolution_main(arguments[1:])
    sys.stderr.write("用法: python -m vivian_agent <versioning|evolution> <子命令>\n")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
