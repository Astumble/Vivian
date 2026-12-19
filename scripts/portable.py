"""Create/verify a portable asset using ONLY immutable files named in a sealed release."""
import argparse
import hashlib
import io
import os
from pathlib import Path
import re
import tempfile
import zipfile

if __package__:
    from .privacy import private, scan
else:
    from privacy import private, scan

ROOT_FILES = {"start-vivian-agent.cmd", "Start Minimal Agent.cmd", "Start Compatibility.cmd",
              "UI操作与快捷键.md", "Agent使用说明.md", "README.md", "build.json"}
REQUIRED = ROOT_FILES | {"VivianAgent/VivianAgent.exe", "VivianAgent/VivianAgent Launcher.exe"}
VERSION = re.compile(r"VivianAgent-M[0-9]+\.[0-9]+_[0-9]{4}-[0-9]{2}-[0-9]{2}")
TEXT = {".md", ".txt", ".json", ".html", ".js", ".css", ".cmd", ".py", ".xml", ".ini", ".conf", ".qml"}


def safe(name):
    parts = name.split("/")
    return bool(parts and all(p and not p.endswith((" ", ".")) and not os.path.isreserved(p)
                              and "\\" not in p and ":" not in p and "\0" not in p for p in parts))


def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def selected(lines):
    files, seen = {}, set()
    for line in lines:
        sha, sep, name = line.partition("  ")
        if not sep or not re.fullmatch("[0-9a-f]{64}", sha) or not safe(name) or name.casefold() in seen:
            raise ValueError("invalid or duplicate manifest entry")
        seen.add(name.casefold())
        if name not in ROOT_FILES and not name.startswith("VivianAgent/"):
            continue
        if "__pycache__" in name.split("/") or name.endswith(".pyc"):
            continue
        if private(name) or (name.endswith(".zip") and name != "VivianAgent/_internal/base_library.zip"):
            raise ValueError("unexpected private data or archive")
        files[name] = sha
    if not REQUIRED <= files.keys():
        raise ValueError("missing entry point or manual")
    return files


def read_checked(root, name):
    path = root / name
    if path.resolve() != path or not path.is_file() or path.stat().st_nlink != 1:
        raise ValueError("non-regular asset")
    return path.read_bytes()


def verify(path, expected):
    if not re.fullmatch("[0-9a-fA-F]{64}", expected) or digest(path) != expected.lower():
        raise ValueError("portable checksum mismatch")
    with zipfile.ZipFile(path) as z:
        prefix = z.namelist()[0].split("/")[0] + "/"
        if not VERSION.fullmatch(prefix[:-1]):
            raise ValueError("invalid release name")
        lines = z.read(prefix + "SHA256.txt").decode("utf8").splitlines()
        files = selected(lines)
        names = {prefix + n for n in files} | {prefix + "Workspace/", prefix + "SHA256.txt"}
        if len(lines) != len(files) or len(names) != len(z.namelist()) or names != set(z.namelist()):
            raise ValueError("unexpected portable entries")
        if z.read(prefix + "Workspace/"):
            raise ValueError("workspace must be empty")
        for name, sha in files.items():
            with z.open(prefix + name) as stream:
                if hashlib.file_digest(stream, "sha256").hexdigest() != sha:
                    raise ValueError("portable member mismatch")
    return len(files)


def build(root, out):
    root = root.absolute()
    if not VERSION.fullmatch(root.name) or root.resolve() != root:
        raise ValueError("invalid version directory")
    lines = read_checked(root, "SHA256.txt").decode("utf8").splitlines()
    files = selected(lines)
    if out.resolve().is_relative_to(root) and out.resolve() != root / "dist/releases":
        raise ValueError("invalid release output")
    out.mkdir(parents=True, exist_ok=True)
    target = out / (root.name + "-windows-x64.zip")
    sums = target.with_suffix(".zip.sha256")
    if target.exists() or sums.exists():
        raise FileExistsError("asset exists")
    with tempfile.TemporaryDirectory(dir=out) as tmp:
        bundle = Path(tmp) / target.name
        write_zip(bundle, root, files)
        sha = digest(bundle)
        count = verify(bundle, sha)
        # Windows rename refuses to replace another process's completed output.
        bundle.rename(target)
        with sums.open("x", encoding="ascii") as f:
            f.write(f"{sha}  {target.name}\n")
    print(count, "portable files verified", sha)
    return target


def write_zip(bundle, root, files):
    prefix = root.name + "/"
    with zipfile.ZipFile(bundle, "x", zipfile.ZIP_DEFLATED) as z:
        for name, sha in sorted(files.items()):
            data = read_checked(root, name)
            if hashlib.sha256(data).hexdigest() != sha:
                raise ValueError("sealed file changed")
            if Path(name).suffix.lower() in TEXT and scan(io.BytesIO(data), len(data)):
                raise ValueError("sensitive text in release")
            z.writestr(prefix + name, data)
        z.writestr(prefix + "Workspace/", b"")
        manifest = "".join(f"{sha}  {name}\n" for name, sha in sorted(files.items()))
        z.writestr(prefix + "SHA256.txt", manifest.encode("utf8"))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("path", type=Path)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--output", type=Path)
    mode.add_argument("--verify-sha256")
    args = parser.parse_args()
    if args.output:
        build(args.path, args.output)
    else:
        print(verify(args.path, args.verify_sha256), "portable files verified")
