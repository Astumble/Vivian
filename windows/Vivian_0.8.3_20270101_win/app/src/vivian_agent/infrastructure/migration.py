"""离线迁移命令。只从已退出的工作区读取，输出独立副本并核验原始字节。"""
import argparse
import hashlib
import json
import os
import re
import uuid
from pathlib import Path
from vivian_agent.config import DESKTOP_LOCK, WORKBENCH_DIR
from vivian_agent.infrastructure.storage import DB, SQLiteRepository, safe, relative


def inventory(root: Path) -> dict[str, str]:
    """不跟随目录链接，拒绝包含运行锁的项目。"""
    result = {}
    for folder, dirs, names in os.walk(root, onerror=fail):
        if Path(folder) == root / WORKBENCH_DIR and ".recovery" in dirs:
            history = Path(folder) / ".recovery"
            if history.is_symlink() or history.is_junction() or not (Path(folder) / DB).is_file():
                raise ValueError("invalid recovery directory")
            if (history / "pending").exists():
                raise ValueError("interrupted write, restore a backup first")
            dirs.remove(".recovery")
        for name in dirs + names:
            item = Path(folder) / name
            if (name.lower().startswith((".env", "credentials.", "secrets."))
                    or name.lower() in {"raven-home", ".raven-home", ".git", ".aws", ".ssh", "raven", ".venv"}
                    or name.lower().endswith((".pem", ".key", ".pfx"))
                    or (name in names and item.stat(follow_symlinks=False).st_nlink > 1)):
                raise ValueError("private configuration or linked data in source")
            if item.is_symlink() or item.is_junction() or name == DESKTOP_LOCK:
                raise ValueError("workspace is active or linked")
            if name in names:
                raw = item.read_bytes()
                if name.lower().endswith(".json"):
                    reject_credentials(raw)
                result[item.relative_to(root).as_posix()] = hashlib.sha256(raw).hexdigest()
    return result


def fail(error: OSError) -> None:
    """不允许忽略目录读取失败。"""
    raise error


def reject_credentials(raw: bytes):
    """阻止带凭据字段的配置进入导入、导出或本地快照。"""
    if re.search(rb'"(?:api[_-]?key(?:list)?|access_token|refresh_token|client_secret|private_key|password)"\s*:', raw, re.I):
        raise ValueError("credential field in source")


def validate_bodies(root: Path, rows: dict[str, bytes]):
    expected = {k.split("/")[1] for k in rows if k.startswith("nodes/") and k.endswith("/meta.json")}
    actual = {p.name for p in (root / "nodes").glob("*") if p.is_dir()}
    if expected != actual:
        raise ValueError("missing or untracked note directory")
    for note in expected:
        for tab in ("task", "context", "log"):
            file = safe(root, f"nodes/{note}/{tab}.md")
            if not file.is_file():
                raise ValueError("missing Markdown")
            file.read_bytes().decode("utf8")


def validate(rows: dict[str, bytes]) -> None:
    """拒绝悬挂连线、权限区与笔记标识冲突。"""
    if "zones/zone-default.json" not in rows or "edges.json" not in rows:
        raise ValueError("missing workspace records")
    for key, raw in rows.items():
        relative(key)
        reject_credentials(raw)
        if not key.endswith(".json") or key.startswith(".recovery/"):
            raise ValueError("invalid record name")
        json.loads(raw)
    notes = {key.split("/")[1]: json.loads(raw) for key, raw in rows.items()
             if key.startswith("nodes/") and key.endswith("/meta.json")}
    zones = {Path(key).stem: json.loads(raw) for key, raw in rows.items() if key.startswith("zones/")}
    for key, row in notes.items():
        if not re.fullmatch("[a-z0-9][a-z0-9-]{2,63}", key) or row["id"] != key or row.get("zone_id", "zone-default") not in zones:
            raise ValueError("invalid note membership")
    for key, zone in zones.items():
        if not re.fullmatch("[a-z0-9][a-z0-9-]{2,63}", key):
            raise ValueError("invalid zone id")
        if zone["id"] != key or any(i not in notes or notes[i].get("zone_id") != key for i in zone.get("members", [])):
            raise ValueError("invalid zone")
    for edge in json.loads(rows["edges.json"]):
        if edge["from"] not in notes or edge["to"] not in notes:
            raise ValueError("dangling edge")


def convert(source: Path, target: Path, *, export: bool = False) -> Path:
    """不覆盖目标。临时副本验证完成后才发布，失败保留诊断现场。"""
    if source.is_symlink() or source.is_junction():
        raise ValueError("linked workspace")
    src, dst = source.resolve(strict=True), target.resolve()
    if dst.exists() or dst.is_relative_to(src) or src.is_relative_to(dst) or target.is_symlink():
        raise ValueError("choose a separate new directory")
    wb = src / WORKBENCH_DIR
    if not wb.is_dir() or (wb / DB).exists() != export:
        raise ValueError("unexpected workspace format")
    before = inventory(src)
    stage = dst.with_name(dst.name + ".partial-" + uuid.uuid4().hex)
    stage.mkdir(parents=True)
    output = stage / WORKBENCH_DIR
    output.mkdir()
    files = {k: v for k, v in before.items() if k != f"{WORKBENCH_DIR}/{DB}"}
    for parent, dirs, _ in os.walk(src):
        if Path(parent) == wb and ".recovery" in dirs:
            dirs.remove(".recovery")
        for name in dirs:
            (stage / (Path(parent) / name).relative_to(src)).mkdir(exist_ok=True)
    if export:
        if any(p for p in wb.rglob("*.json") if "area-backups" not in p.relative_to(wb).parts):
            raise ValueError("mixed JSON and SQLite records")
        repository = SQLiteRepository(wb)
        rows = repository.snapshot()
    else:
        rows = {p.relative_to(wb).as_posix(): p.read_bytes() for p in wb.rglob("*.json")
                if "area-backups" not in p.relative_to(wb).parts}
    validate(rows)
    validate_bodies(wb, rows)
    if not export:
        db = SQLiteRepository(output, create=True)
        db.import_rows(rows)
        (output / ".recovery").mkdir()
        if db.snapshot() != rows:
            raise ValueError("database verification failed")
        for name in rows:
            del files[f"{WORKBENCH_DIR}/{name}"]
        files[f"{WORKBENCH_DIR}/{DB}"] = hashlib.sha256((output / DB).read_bytes()).hexdigest()
    else:
        for name, raw in rows.items():
            put(output, name, raw)
            files[f"{WORKBENCH_DIR}/{name}"] = hashlib.sha256(raw).hexdigest()
    for name in before:
        if name in files and name != f"{WORKBENCH_DIR}/{DB}":
            put(stage, name, safe(src, name).read_bytes())
    if inventory(src) != before or inventory(stage) != files:
        raise ValueError("workspace changed or copy incomplete")
    stage.rename(dst)
    return dst


def put(root: Path, key: str, raw: bytes) -> None:
    """目标文件只允许首次创建。"""
    path = safe(root, key)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("xb") as f:
        f.write(raw)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("target", type=Path)
    parser.add_argument("--export", action="store_true")
    args = parser.parse_args()
    print(convert(args.source, args.target, export=args.export))
