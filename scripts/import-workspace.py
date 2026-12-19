"""Copy and verify a legacy workspace into a new, unused destination."""
import argparse
from hashlib import sha256
from pathlib import Path
import shutil
import tempfile


def manifest(root):
    return {p.relative_to(root): sha256(p.read_bytes()).hexdigest()
            for p in root.rglob("*") if p.is_file()}


def migrate(source, destination):
    source = Path(source).resolve()
    destination = Path(destination).resolve()
    if destination.exists() or source == destination or source in destination.parents:
        raise ValueError("请选择原工作区之外尚不存在的目标目录")
    store = source / ".fusion-workbench"
    if not store.is_dir():
        raise ValueError("未找到 .fusion-workbench")
    destination.parent.mkdir(parents=True, exist_ok=True)
    items = [Path(".fusion-workbench"), Path("native_app/.runtime/open-windows.json"),
             Path("native_app/.runtime/geometry")]
    with tempfile.TemporaryDirectory(dir=destination.parent) as temp:
        staging = Path(temp) / "workspace"
        for item in items:
            original, target = source / item, staging / item
            if not original.exists():
                continue
            if any(p.is_symlink() or p.is_junction() for p in [original, *original.rglob("*")]):
                raise ValueError("源目录含符号链接或目录联接")
            target.parent.mkdir(parents=True, exist_ok=True)
            if original.is_dir():
                before = manifest(original)
                shutil.copytree(original, target)
                if before != manifest(target) or before != manifest(original):
                    raise IOError("迁移校验失败")
            else:
                shutil.copy2(original, target)
                if original.read_bytes() != target.read_bytes():
                    raise IOError("布局校验失败")
        staging.rename(destination)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("destination", type=Path)
    args = parser.parse_args()
    migrate(args.source, args.destination)

