"""Read-only directory and ZIP input. Archive paths are never extracted."""
from collections import Counter
import hashlib
import os
import re
from pathlib import Path
import stat
import zipfile

IGNORE = {'.venv', 'venv', 'node_modules', '.git', '.hg', '__pycache__', '.mypy_cache',
          '.pytest_cache', '.ruff_cache', '.scratch', '.runtime', '.vivian-next', '.vivian-7',
          'outputs', 'tmp', '__macosx'}
HIDDEN = {'.pem','.pfx','.key','.kdbx','.p12','.der','.crt','.jks','.keystore','.asc','.pkl',
          '.onnx','.npz','.pt','.safetensors','.db','.sqlite','.sqlite3','.exe','.dll','.bin',
          '.png','.gif','.webp','.jpg','.ico','.wav','.mp3','.zip','.pdf','.woff2','.pyc'}


_RUNTIME_DIRS = frozenset("""
    reports report proof data logs log history sessions session recordings recording traces trace
    .cache cache __snapshots__ _archive checkpoints test_report results result screenshots captures
    attachments workspace workspaces vivianlive2d profile profiles .config .ssh .vscode .idea
    conversations conversations_cache transcripts dumps device-cache .local .history .vivian
""".split())
_SOURCE = frozenset("""
    .py .pyi .pyw .js .mjs .cjs .jsx .ts .tsx .html .htm .css .scss .less .vue .svelte
    .c .h .cc .cpp .hpp .cs .csproj .sln .java .go .rs .swift .kt .dart .qml .qrc .ui
    .sh .cmd .bat .ps1 .vbs .lua .sql .proto .md .rst .toml .ini .cfg .lock .yml .yaml
""".split())
_MANIFESTS = frozenset("""
    .gitignore .gitattributes .editorconfig license readme makefile dockerfile cmakelists.txt
    package.json package-lock.json tsconfig.json jsconfig.json requirements.txt
    requirements-dev.txt manifest.json version.json
""".split())
_PRIVATE_LABEL = re.compile(
    r"(?:^|[-_.])(?:chat|history|logs?|observed|session|metrics?|prediction|attention|"
    r"recordings?|transcript|diagnostics?|profile|runtime|turns?|events?|traces?|captures?)(?:$|[-_.])")


def private_entry(path):
    """One adjacent-comparison policy, before reading a file, including inside ZIPs."""
    *dirs, file = (part.casefold().rstrip(" .") for part in path.replace("\\", "/").split("/"))
    private = "运行或隐私资料"
    if (set(dirs) & _RUNTIME_DIRS
            or any(d.startswith(("lab-", "out-lab-", "joint-", "vivianinspector-check-")) for d in dirs)
            or any(t in path.casefold() for t in ("secret","credential","password","token.json","api_key"))):
        return private
    if not file:  # Directory lookup by the live watcher and the traversal below.
        return ""
    if file.startswith((".env",".netrc",".npmrc",".pypirc","id_rsa","id_ed25519")):
        return private
    suffix = Path(file).suffix
    if suffix in {".md",".html",".htm",".json",".txt",".ini",".yaml",".yml",".toml"} and (
            _PRIVATE_LABEL.search(file) or any(k in file for k in ("聊天记录","会话记录","运行记录","录音","截图"))):
        return private
    if file in _MANIFESTS or suffix in _SOURCE:
        return ""
    if suffix==".json" and (set(dirs) & {"contracts","schemas","seed","models"} or
                             file.endswith((".schema.json",".model3.json",".motion3.json",".exp3.json"))):
        return ""
    if suffix==".txt" and dirs and dirs[0] in {"requirements","models"}:
        return ""
    if suffix in {".onnx",".pt",".safetensors",".task",".bin",".npz",".pth",".ckpt"} and dirs[:1]==["models"]:
        return ""
    if suffix in {".png",".jpg",".webp",".ico",".svg",".woff2",".ttf",".moc3"} and (
            dirs[:1]==["app"] or set(dirs) & {"assets","icons","fonts"} or file=="mark.ico"):
        return ""
    if suffix in {".exe",".dll"} and (not dirs or dirs[0] in {"app","harness"}):
        return ""
    return private


def ignore(path):
    *dirs, file = path.lower().split('/')
    # M01 uses TemporaryDirectory(dir=.../vector_lab) for its isolated tests.
    if (dirs[:3]==['qa','m01','vector_lab'] and len(dirs)>3
            and re.fullmatch(r'tmp[a-z0-9_]{8}',dirs[3])):
        return 'M01 临时实验'
    for d in dirs:
        if d in IGNORE or d.startswith('.fusion-') or (d.startswith('lab-') and 'vector_lab' in dirs):
            return d
    if file == '.desktop.lock' or file.endswith(('.pyc', '.pyo', '.log', '.sqlite', '.sqlite3', '.sqlite-shm', '.sqlite-wal')):
        return '运行数据'
    if file in ('.ds_store','thumbs.db'):
        return '系统文件'
    return ''


def allow_text(path, n):
    path = path.lower()
    name = path.split('/')[-1]
    if n > 1024**2 or Path(name).suffix in HIDDEN or path.startswith('reports/'):
        return False
    if name.startswith(('.env', 'id_rsa', 'id_ed25519', '.netrc', '.npmrc', '.pypirc')):
        return False
    return not any(word in path for word in ('secret','credential','password','token.json','holdout/','api_key'))


def plain_text(data):
    try:
        if data.startswith((b'\xff\xfe', b'\xfe\xff')):
            text = data.decode('utf-16')
        elif b'\x00' in data:
            return None
        else:
            text = data.decode('utf-8')
        if text.count('\n') <= 16000 and max(map(len,text.splitlines()), default=0) <= 50000:
            return text.encode()
    except UnicodeError:
        pass
    return None


def disk_entries(source, skip, notify, *, adjacent=False):
    todo = [source]
    while todo:
        folder = todo.pop()
        notify(0, 0, folder.name)
        with os.scandir(folder) as entries:
            for f in entries:
                path = Path(f.path)
                rel = path.relative_to(source).as_posix()
                if f.is_symlink() or (hasattr(f, 'is_junction') and f.is_junction()):
                    skip['链接'] += 1
                elif f.is_dir(follow_symlinks=False):
                    reason = ignore(rel + '/') or (adjacent and private_entry(rel + '/'))
                    if reason:
                        skip[reason] += 1
                    else:
                        todo.append(path)
                elif reason := ignore(rel):
                    skip[reason] += 1
                elif f.is_file(follow_symlinks=False):
                    s = f.stat()
                    yield rel, path, s.st_size, s.st_mtime_ns


def zip_entries(z, skip, *, adjacent=False):
    paths = []
    for f in z.infolist():
        p = f.filename.replace('\\','/')
        if f.is_dir() or p.startswith('__MACOSX/'):
            continue
        if ':' in p or any(part in ('', '.', '..') for part in p.split('/')):
            raise ValueError('ZIP 内含不规范的文件路径。')
        if stat.S_ISLNK(f.external_attr >> 16):
            skip['链接'] += 1
            continue
        paths.append((p, f))
    roots = {p.split('/')[0].casefold() for p,_ in paths}
    # Keep a single project-level app/ or src/ folder intact.
    wrap = len(roots)==1 and all('/' in p for p,_ in paths) and not roots & (
        IGNORE | {'app','qa','reports','models','src','tests','scripts','contracts'})
    for p, f in paths:
        # A single "data/" (or temporary) root is still private. Check before
        # stripping an optional archive wrapper, and again on the relative path.
        if adjacent and (ignore(p) or private_entry(p.split('/')[0]+'/')):
            skip['运行或隐私资料']+=1
            continue
        if wrap:
            p = p.split('/', 1)[1]
        if reason := ignore(p):
            skip[reason] += 1
        else:
            yield p, f, f.file_size, None


def digest_file(stream, size, keep, progress):
    sha = hashlib.sha256()
    buf = bytearray()
    n = 0
    while chunk := stream.read(1024*1024):
        n += len(chunk)
        sha.update(chunk)
        if keep and n <= size:
            buf.extend(chunk)
        if n >= 8*1024*1024:
            progress()
    if n != size:
        raise ValueError('扫描中文件大小发生变化。请等写入完成后重新导入。')
    return sha.hexdigest(), plain_text(bytes(buf)) if keep else None


def scan(source, save_text, notify, *, adjacent=False):
    skip = Counter()
    z = None
    try:
        if source.is_dir():
            entries = list(disk_entries(source, skip, notify, adjacent=adjacent))
        elif source.suffix.lower() == '.zip':
            z = zipfile.ZipFile(source, metadata_encoding='gb18030')
            entries = list(zip_entries(z, skip, adjacent=adjacent))
            if sum(row[2] for row in entries) > 24 * 1024**3:
                raise ValueError('ZIP 解压内容超过 24 GiB，请导入解压后的项目目录。')
        else:
            raise ValueError('请导入项目文件夹或 ZIP。')
        if not entries:
            raise ValueError('没有找到可比较的文件。请选择项目根目录。')
        files, seen = {}, set()
        for i, (p, item, size, stamp) in enumerate(entries, 1):
            if adjacent and private_entry(p):
                skip["运行或隐私资料"]+=1
                continue
            if p.casefold() in seen:
                raise ValueError('发现重名文件，请核对路径。' + p)
            seen.add(p.casefold())
            notify(i, len(entries), p)
            with z.open(item) if z else item.open('rb') as stream:
                sha, text = digest_file(stream, size, allow_text(p, size), lambda: notify(i, len(entries), p))
            if text is not None:
                save_text(sha, text)
            files[p] = [sha, size, text is not None]
        if not z:
            after = {p:(n,t) for p,_,n,t in disk_entries(source, Counter(), notify, adjacent=adjacent)}
            if after != {p:(n,t) for p,_,n,t in entries}:
                raise ValueError('扫描期间项目发生变化。没有保存本轮，请等文件写入完成再试。')
        if not files:
            raise ValueError('没有可比较的项目源文件。')
        return dict(files=files, skipped=dict(skip), source=str(source))
    finally:
        if z:
            z.close()
