"""验证快照清单，仅允许显式解包至全新目录。"""
import argparse
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import zipfile
import runpy

ROOT = Path(__file__).resolve().parents[1]
# 恢复环境不要求已安装项目依赖，只从本机工具所在源码加载身份常量。
identity = runpy.run_path(str(ROOT / "src/vivian_agent/shared/identity.py"))
PRODUCTS = (identity["PRODUCT_NAME"], identity["R11_NAMESPACE"])


def digest(path):
    """读取文件指纹。"""
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def resolve_snapshot(folder):
    """旧版还原清单和新版随包源码均可选择，不访问 Workspace。"""
    if (folder / "build.json").is_file():
        meta = json.loads((folder / "build.json").read_text("utf8"))
        product = folder.name.partition("-")[0]
        if product not in PRODUCTS or folder.name != f"{product}-{meta['product']}_{meta['date']}":
            raise ValueError("version mismatch")
        path = folder / "dist/handoff" / f"{product}-{meta['product']}-UI-Source.zip"
        if path.resolve() != path.absolute() or digest(path) != meta["source_zip_sha256"]:
            raise ValueError("source archive mismatch")
        with zipfile.ZipFile(path) as z:
            expected = {name: hashlib.sha256(z.read(name)).hexdigest() for name in z.namelist()}
        if hashlib.sha256(json.dumps(expected, sort_keys=True).encode()).hexdigest() != meta["source_sha256"]:
            raise ValueError("source fingerprint mismatch")
        return path, expected
    if not (folder / "source-full.zip").exists():
        choices = list((folder / "Rollback").glob("*/source-full.zip"))
        if len(choices) != 1:
            raise ValueError("specify the exact snapshot directory")
        folder = choices[0].parent
    sums = {s[66:]: s[:64] for s in (folder / "SHA256.txt").read_text("utf8").splitlines()}
    for name in ["source-full.zip", "source-manifest.json"]:
        if sums[name] != digest(folder / name):
            raise ValueError(name)
    return folder / "source-full.zip", json.loads((folder / "source-manifest.json").read_text("utf8"))


def check(folder, target):
    """先核验全部字节，最后才创建恢复目录。"""
    bundle, expected = resolve_snapshot(folder)
    with zipfile.ZipFile(bundle) as archive:
        if sorted(archive.namelist()) != sorted(expected):
            raise ValueError("manifest mismatch")
        if len({key.casefold() for key in expected}) != len(expected):
            raise ValueError("duplicate path")
        changes = []
        for name, sha in expected.items():
            parts = PurePosixPath(name).parts
            if (any(not p or p.endswith((" ", ".")) or os.path.isreserved(p)
                    or p.lower() in {".git", ".fusion-workbench", "userdata", "workspace", "raven"}
                    for p in name.split("/"))):
                raise ValueError("unsafe path")
            if not parts or ".." in parts or Path(name).anchor or ":" in name or "\\" in name:
                raise ValueError("unsafe path")
            if hashlib.sha256(archive.read(name)).hexdigest() != sha:
                raise ValueError(name)
            path = ROOT / name
            if path.resolve() != path or not path.is_file() or digest(path) != sha:
                changes.append(name)
        print(f"Verified {len(expected)} files. Changed or moved: {len(changes)}")
        for name in changes:
            print(name)
        if target:
            if (target.absolute() != target.resolve() or target.exists()
                    or any(part.lower().startswith(tuple(p.lower() + "-m" for p in PRODUCTS)) and "_" in part for part in target.parts)
                    or any(part.lower() in {".fusion-workbench", "workspace", ".git", "raven", "userdata",
                                             "agent_workspace", "agent_workspaces"} for part in target.parts)):
                raise ValueError("choose a new independent directory")
            target.mkdir()
            for name, sha in expected.items():
                path = target / name
                path.parent.mkdir(parents=True, exist_ok=True)
                with path.open("xb") as f:
                    f.write(archive.read(name))
                if digest(path) != sha:
                    raise ValueError(name)
            print("Restored and verified", target)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("snapshot", type=Path)
    parser.add_argument("--target", type=Path)
    args = parser.parse_args()
    check(args.snapshot, args.target)
