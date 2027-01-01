"""启动当前 M01 内存实验。--check 仅用离屏测试当次创建的合成语料。"""
import argparse
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

BASE = Path(__file__).resolve().parent


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path, help="指定 Vivian 项目根目录")
    parser.add_argument("--check", action="store_true", help="离屏检查空启动、输入语料、训练和续写")
    args = parser.parse_args()
    source = args.source.resolve(strict=True)
    if not (source / "qa/M01/vector_lab/run.py").is_file():
        parser.error("未找到指定项目的 M01 入口")
    sys.path.insert(0, str(source))
    from qa.M01.vector_lab import run

    if run.WORK.resolve() != source:
        raise RuntimeError("M01 实验模块与指定项目不一致")
    scratch = BASE / ".scratch"
    scratch.mkdir(exist_ok=True)
    with TemporaryDirectory(dir=scratch, prefix="live-lab-qt-") as folder:
        run.isolate(Path(folder), args.check)
        # 正常入口等用户提交。离屏检查复用随版表单测试，不替换桥或导入训练记录。
        return run.start(None, args.check, train_smoke=args.check, memory_only=True)


if __name__ == "__main__":
    raise SystemExit(main())
