"""Offline Git privacy checks. Never echo content, filenames or credential fragments."""
import argparse
import hashlib
from collections import Counter
import json
from pathlib import Path
import re
import subprocess

PRIVATE = {
    ".fusion-workbench", ".fusion-skills", ".fusion-store", ".fusion-dev", "workspace",
    "workspaces", "userdata", "agent_workspace", "agent_workspaces", "raven-home", ".handoff-tmp",
    ".venv", ".runtime", ".ssh", ".aws", "node_modules", "__pycache__", ".git", ".codex",
}
SECRET = re.compile(
    rb"(?i)(?:\bsk-[a-z0-9_-]{18,}|\bgh[pousr]_[a-z0-9]{25,}|\bgithub_pat_[a-z0-9_]{30,}"
    rb"|\b(?:AKIA|ASIA)[0-9A-Z]{16}\b|\bAIza[a-z0-9_-]{32,}|-----BEGIN (?:[A-Z0-9 ]+ )?PRIVATE KEY-----"
    rb"|\bbearer +[a-z0-9._~+/=-]{20,}|https?://[^/\s:@]+:[^/\s@]+@"
    rb"|(?<!TextInput[.])(?:api[_-]?key|access[_-]?token|client[_-]?secret|password|auth[_-]?token|secret[_-]?key)"
    rb"""["']?\s*[:=]\s*["']?[a-z0-9.+_~/-]{16,})"""
)
PROFILE = re.compile(rb"(?i)(?:[a-z]:[\\/]+users[\\/]+|/(?:home|users)/)[^\\/\s<>$%]+[\\/]")
BLOCK = 1024 * 1024


def private(name):
    parts = name.lower().replace("\\", "/").split("/")
    leaf = parts[-1]
    return bool(PRIVATE.intersection(parts) or any(re.match(r"^[a-z0-9]+agent-m", p) and "_" in p for p in parts[:-1])
                or leaf == ".desktop.lock" or leaf == "fusion.toml"
                or (leaf.startswith(".env") and leaf != ".env.example")
                or re.search(r"\.(?:db|sqlite3?|pem|pfx|key|p12|kdbx|log)(?:$|[-.])", leaf)
                or leaf in {"credentials.json", "secrets.json", "id_rsa", "id_ed25519"})


# Exact synthetic sentinel in tests_ours/test_workbench_models.py, never a whole-file exemption.
FIXTURES = {
    "dd31bff31447c2bddbc6aa71eb12e5560ab7a6d4d5981c04cce01ae45f655824",
    "fbddae166ead16d1dd67736b19403ab1ac0095e344f663573848af911a7ce273",  # invalid test URL prefix
}
HINTS = (b"sk-", b"gh", b"github_pat_", b"akia", b"asia", b"aiza", b"-----begin", b"bearer",
         b"http", b"api", b"access", b"client", b"password", b"auth", b"secret")


def scan(stream, size):
    """Inspect byte patterns even in binary blobs. Include UTF-16 ASCII tokens."""
    tail = b""
    found = set()
    while size:
        chunk = stream.read(min(size, BLOCK))
        if not chunk:
            raise ValueError("incomplete object")
        size -= len(chunk)
        data = tail + chunk
        tail = data[-1024:]
        if b"\0" in data:
            data = data.replace(b"\0", b"")
        lower = data.lower()
        if any(token in lower for token in HINTS):
            if any(hashlib.sha256(m[0]).hexdigest() not in FIXTURES for m in SECRET.finditer(data)):
                found.add("credential-pattern")
        if b"users" in lower or b"/home/" in lower:
            if any(not m[0].endswith((b".../", b"...\\")) for m in PROFILE.finditer(data)):
                found.add("user-path")
    return found


def git(repo, *args):
    return subprocess.check_output(["git", "-C", str(repo), *args])


def entries(repo, staged, counts):
    """Inspect every reachable commit tree, including paths renamed without byte changes."""
    if staged:
        raw = git(repo, "diff", "--cached", "--name-only", "-z", "--diff-filter=ACMRT", "--no-renames")
        selected = set(raw.split(b"\0"))
        trees = [git(repo, "ls-files", "-s", "-z")]
    else:
        commits = git(repo, "rev-list", "--all").splitlines()
        counts["commits"] = len(commits)
        refs = git(repo, "for-each-ref", "--format=%(objecttype) %(objectname)").splitlines()
        roots = {line.split()[1] for line in refs if line.startswith(b"tree ")}
        counts["direct-trees"] = len(roots)
        trees = (git(repo, "ls-tree", "-r", "-z", rev.decode()) for rev in [*commits, *roots])
    paths, objects = set(), set()
    for tree in trees:
        for line in tree.split(b"\0"):
            if not line:
                continue
            meta, path = line.split(b"\t", 1)
            if staged and path not in selected:
                continue
            mode, kind, oid = meta.split()
            if mode in (b"120000", b"160000"):
                counts["links"] += 1
            objects.add(kind if staged else oid)
            paths.add(path)
    counts["paths"] = len(paths)
    counts["private-paths"] = sum(private(p.decode("utf8", "replace")) for p in paths)
    if not staged:
        objects.update(git(repo, "rev-list", "--all", "--objects", "--no-object-names").splitlines())
    return objects


def audit(repo, staged=False):
    counts = Counter()
    objects = entries(repo, staged, counts)
    cmd = ["git", "-C", str(repo), "cat-file", "--batch"]
    with subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE) as proc:
        try:
            for oid in sorted(objects):
                proc.stdin.write(oid + b"\n")
                proc.stdin.flush()
                header = proc.stdout.readline().split()
                if len(header) != 3 or header[0] != oid:
                    raise ValueError("object unavailable")
                kind = header[1].decode()
                counts[kind] += 1
                hits = scan(proc.stdout, int(header[2]))
                if kind != "tree":
                    counts.update(hits)
                    if hits:
                        print(oid.decode()[:12], kind, sorted(hits))
                if proc.stdout.read(1) != b"\n":
                    raise ValueError("object framing")
        finally:
            proc.stdin.close()
        if proc.wait():
            raise RuntimeError("Git read failed")
    return counts


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--repo", type=Path, default=Path.cwd())
    parser.add_argument("--staged", action="store_true")
    args = parser.parse_args()
    result = audit(args.repo, args.staged)
    print(json.dumps(result, sort_keys=True))
    raise SystemExit(int(any(result[key] for key in ("credential-pattern", "private-paths", "user-path", "links"))))
