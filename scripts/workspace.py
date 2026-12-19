"""离线工具。仅向一个未占用的新路径写入结果。"""
import argparse
from pathlib import Path
from tempfile import TemporaryDirectory

from vivian_agent.infrastructure.migration import convert
from vivian_agent.infrastructure.recovery import restore
from vivian_agent.workbench.api import WorkbenchService


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("new", "import", "export", "restore"))
    parser.add_argument("target", type=Path)
    parser.add_argument("source", nargs="?", type=Path)
    args = parser.parse_args()
    if args.target.exists() or args.target.is_symlink():
        parser.error("choose a new target")
    if (args.action == "new") != (args.source is None):
        parser.error("provide source only for import, export or restore")
    if args.action == "new":
        with TemporaryDirectory(prefix="fusion-empty-") as temp:
            original = Path(temp)
            WorkbenchService(original).turns.shutdown()
            print(convert(original, args.target))
    elif args.action == "restore":
        print(restore(args.source, args.target))
    else:
        print(convert(args.source, args.target, export=args.action == "export"))


if __name__ == "__main__":
    main()
