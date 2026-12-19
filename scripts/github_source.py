"""Build a fresh, reviewable source zip without copying the developer's .git or local archives."""
import argparse
import hashlib
import io
import json
from pathlib import Path
import zipfile

if __package__:
    from .privacy import private, scan
else:
    from privacy import private, scan

ROOT = Path(__file__).resolve().parents[1]
FILES = (
    ".env.example", ".gitignore", ".pre-commit-config.yaml", "pyproject.toml", "uv.lock",
    "README.md", "CONTRIBUTING.md", "CHANGELOG.md", "start-vivian-agent.cmd", "run.cmd", "run.ps1",
    "docs/CODE-STANDARD.md", "docs/handoff/UI操作与快捷键.md", "docs/handoff/Agent使用说明.md",
    ".github/workflows/windows.yml",
)
LIB = "_archive/csharp-shell/native_app/lib/"
LIBS = ("Microsoft.Web.WebView2.Core.dll", "Microsoft.Web.WebView2.WinForms.dll", "WebView2Loader.dll")
FOLDERS = ("src", "native_app", "vivian_agent", "contracts", "scripts", "tools", "tests", "tests_ours",
           "desktop_ui/RhineLabUI", "docs/adr", "docs/engineering")
SKIP = {"node_modules", "__pycache__", ".pytest_cache", ".runtime", ".git", ".venv", "dist", "build"}
EXTENSIONS = set("""
.py .pyw .ps1 .js .mjs .ts .css .html .ico .svg .png .md .txt .woff2 .ogg .mp3 .wav .pdf .blend
.glb .webmanifest .json .cs .xaml .cmd .vbs .xml
""".split())


def check_path(root, path):
    for p in [path, *path.parents]:
        if p == root:
            break
        if p.is_symlink() or p.is_junction():
            raise ValueError("linked source")
    if not path.is_relative_to(root) or private(path.relative_to(root).as_posix()):
        raise ValueError("private path in source")


def candidates(root):
    for name in (*FILES, *(LIB + f for f in LIBS)):
        path = root / name
        check_path(root, path)
        yield path
    for name in FOLDERS:
        folder = root / name
        check_path(root, folder)
        if not folder.is_dir():
            raise ValueError("missing source folder")
        for base, dirs, files in folder.walk(on_error=raise_error):
            dirs[:] = [d for d in dirs if d not in SKIP]
            for d in dirs:
                check_path(root, base / d)
            for f in files:
                path = base / f
                check_path(root, path)
                if path.suffix.lower() not in EXTENSIONS and f not in {"LICENSE", ".gitignore"}:
                    raise ValueError("unreviewed file type in source")
                yield path


def raise_error(error):
    raise error


def manifest(root):
    files = {}
    for path in sorted(candidates(root)):
        if not path.is_file() or path.stat().st_nlink != 1:
            raise ValueError("source must be a regular independent file")
        data = path.read_bytes()
        hits = scan(io.BytesIO(data), len(data))
        digest = hashlib.sha256(data).hexdigest()
        if hits:
            raise ValueError(f"privacy review required: {digest[:12]} {sorted(hits)}")
        files[path.relative_to(root).as_posix()] = digest
    return files


def export(root, output):
    files = manifest(root)
    with zipfile.ZipFile(output, "x", compression=zipfile.ZIP_DEFLATED) as archive:
        for name, digest in files.items():
            data = (root / name).read_bytes()
            if hashlib.sha256(data).hexdigest() != digest:
                raise ValueError("source changed")
            archive.writestr(zipfile.ZipInfo(name, (2020, 1, 1, 0, 0, 0)), data, zipfile.ZIP_DEFLATED)
    with zipfile.ZipFile(output) as archive:
        if {n: hashlib.sha256(archive.read(n)).hexdigest() for n in archive.namelist()} != files:
            raise ValueError("zip mismatch")
    return files


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    result = export(ROOT, args.output) if args.output else manifest(ROOT)
    print(len(result), "source files verified", hashlib.sha256(json.dumps(result, sort_keys=True).encode()).hexdigest())
