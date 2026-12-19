"""在独立目录准备交付文件，校验字节，不读取用户工作区。"""
import argparse
import hashlib
import re
import json
from pathlib import Path
import subprocess
import sys
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from vivian_agent.build_info import PRODUCT, __version__, api_major
from vivian_agent.infrastructure.storage import VERSION


def hash_file(path):
    """分块校验。"""
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def sources():
    """工程源文件白名单，排除生成目录及外部宿主。"""
    roots = ["src", "vivian_agent", "native_app", "contracts", "tests", "tests_ours", "docs", "scripts",
             "tools", "_archive/csharp-shell", "desktop_ui/RhineLabUI"]
    names = [".env.example", "run.cmd", "run.ps1", ".gitignore", ".pre-commit-config.yaml", "uv.lock", "pyproject.toml"]
    def walk(folder):
        for p in folder.iterdir():
            if p.is_symlink() or p.is_junction():
                raise ValueError("linked source")
            if p.name in {"__pycache__", ".runtime", "node_modules", "dist", ".git", ".venv", ".pytest_cache"}:
                continue
            if (p.name.lower().startswith(".env") or p.name.lower() in {"credentials.json", "secrets.json"}
                    or p.suffix.lower() in {".pem", ".key", ".pfx", ".sqlite3", ".log", ".pyc", ".p12", ".db"}):
                raise ValueError("private or generated file in source")
            if p.is_dir():
                yield from walk(p)
            else:
                yield p
    files = [ROOT / name for name in names] + list(ROOT.glob("*.md"))
    files.extend(p for folder in roots for p in walk(ROOT / folder))
    files.extend([ROOT / ".github/workflows/windows.yml", ROOT / "start-vivian-agent.cmd"])
    return {p.relative_to(ROOT).as_posix(): hash_file(p) for p in sorted(files)}


def archive(path, files):
    """逐个比对压缩包内的字节与初始指纹。"""
    with zipfile.ZipFile(path, "x", zipfile.ZIP_DEFLATED) as z:
        for name in files:
            z.write(ROOT / name, name)
    with zipfile.ZipFile(path) as z:
        if {k: hashlib.sha256(z.read(k)).hexdigest() for k in z.namelist()} != files:
            raise ValueError("source changed while archiving")


def previous_release():
    """只采用项目根目录中真实存在、版本号低于目标的最新发行版。"""
    current = tuple(map(int, PRODUCT[1:].split(".")))
    options = []
    for path in ROOT.glob("VivianAgent-M*_*"):
        match = re.fullmatch(r"VivianAgent-M([0-9]+)\.([0-9]+)_([0-9]{4}-[0-9]{2}-[0-9]{2})", path.name)
        if not match or not path.is_dir() or path.resolve() != path:
            continue
        version = (int(match[1]), int(match[2]))
        if version < current and (path / "VivianAgent/VivianAgent.exe").is_file():
            options.append((version, match[3], path.name))
    return max(options)[2] if options else None


def workspace_entry(stage, version, relative):
    cmd = stage / f"Open {version} Workspace.cmd"
    text = f"""@echo off
setlocal
set "project=%~dp0{relative}\\Workspace"
if not exist "%project%\\.fusion-workbench\\" (
  echo Original workspace not found.
  exit /b 1
)
"%~dp0VivianAgent\\VivianAgent Launcher.exe" --workspace "%project%"
"""
    with cmd.open("x", encoding="ascii") as f:
        f.write(text)


def prepare(stage, date, staged=False):
    """旧版入口只引用已有数据，不复制或迁移。"""
    if staged and (stage.resolve().parents[1] != ROOT / ".handoff-tmp"
                   or not stage.parent.name.startswith("build-") or stage.resolve() != stage.absolute()):
        raise ValueError("unexpected staging path")
    (stage / "Workspace").mkdir()
    prefix = "..\\" * (3 if staged else 1)
    previous = previous_release()
    if previous:
        version = previous.split("_")[0].removeprefix("VivianAgent-")
        workspace_entry(stage, version, prefix + previous)
    legacy = ROOT / "UserData/M13.20/Workspace/.fusion-workbench"
    if PRODUCT == "M13.23" and legacy.is_dir() and legacy.resolve() == legacy:
        workspace_entry(stage, "M13.20", prefix + "UserData\\M13.20")
    (stage / "README.md").write_text(f"""# VivianAgent {PRODUCT} · {date}

start-vivian-agent.cmd 打开三维项目库。Start Minimal Agent.cmd 进入本版独立工作区。
显卡异常时运行 Start Compatibility.cmd。请先在新工作区尝试「离线助手 · 审批演练」。
Open 开头的入口仅见于本机目录，使用相对位置直接打开对应原目录，移动目录后请用项目库选择。请先退出旧版本。试用时请勿用旧项目测试写入。
正文与操作记录保存在项目内。不要将含个人数据的 Workspace 随程序分发。
参阅 [操作手册](UI操作与快捷键.md) 与 [智能体说明](Agent使用说明.md)。
本机源码包在 dist/handoff。便携 ZIP 不含旧项目入口和源码包。初始校验清单不包含可写的 Workspace 及清单自身。此构建未做代码签名。
""", encoding="utf8")


def seal(stage, date):
    """构建号只引用当前版本定义和本次快照。"""
    if stage.name != f"VivianAgent-{PRODUCT}_{date}" or not (stage / "VivianAgent/VivianAgent.exe").is_file():
        raise ValueError("invalid stage")
    if any((stage / "Workspace").iterdir()):
        raise ValueError("release workspace must be empty")
    files = sources()
    stamp = hashlib.sha256(json.dumps(files, sort_keys=True).encode()).hexdigest()
    head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True, text=True)
    info = dict(product=PRODUCT, version=__version__, date=date, git=head.stdout.strip() or None,
                source_sha256=stamp, api=api_major(), schema=VERSION)
    handoff = stage / "dist/handoff"
    handoff.mkdir(parents=True, exist_ok=True)
    bundle = handoff / f"VivianAgent-{PRODUCT}-UI-Source.zip"
    archive(bundle, files)
    info["source_zip_sha256"] = hash_file(bundle)
    (stage / "build.json").write_text(json.dumps(info, indent=2), "utf8")
    manifest = {p.relative_to(stage).as_posix(): hash_file(p) for p in sorted(stage.rglob("*")) if p.is_file()}
    with (stage / "SHA256.txt").open("x", encoding="utf8") as f:
        f.writelines(f"{value}  {name}\n" for name, value in manifest.items())
    for name, value in manifest.items():
        if hash_file(stage / name) != value:
            raise ValueError(name)
    print(len(files), "source files and", len(manifest), "release checksums verified")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=["prepare", "seal", "snapshot", "version", "previous"])
    parser.add_argument("path", type=Path, nargs="?")
    parser.add_argument("date", nargs="?")
    parser.add_argument("--staged", action="store_true")
    args = parser.parse_args()
    if args.action == "version":
        print(PRODUCT)
    elif args.action == "previous":
        print(previous_release() or "")
    elif args.action == "snapshot":
        archive(args.path, sources())
    elif args.action == "prepare":
        prepare(args.path, args.date, args.staged)
    else:
        seal(args.path, args.date)
