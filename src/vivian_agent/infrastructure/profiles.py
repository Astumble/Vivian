"""用户配置仅保存模型和目标地址。工作区不能指定凭据或更改请求地址。"""
import json
import os
from dataclasses import asdict
from pathlib import Path

from vivian_agent.infrastructure.chat_provider import Profile
from vivian_agent.shared.identity import user_area
from vivian_agent.ports.secrets import SecretStore
from vivian_agent.shared.atomic_io import write_json_atomic


def profile_directory() -> Path:
    base = os.environ.get("LOCALAPPDATA")
    if not base or not Path(base).is_absolute():
        raise ValueError("missing user application directory")
    return user_area(Path(base), "providers")


def read_profile(path: Path) -> Profile:
    if path.is_symlink() or path.stat().st_size > 8192:
        raise ValueError("invalid profile")
    data = json.loads(path.read_text("utf8"))
    profile = Profile(**data)
    if path.name != profile.name + ".json":
        raise ValueError("profile name mismatch")
    return profile


def profiles() -> list[Profile]:
    """没有凭据配置时，离线功能可照常启动。"""
    try:
        root = profile_directory()
        paths = sorted(root.glob("*.json")) if root.is_dir() else []
    except (ValueError, OSError):
        return []
    result = []
    for path in paths:
        try:
            result.append(read_profile(path))
        except (TypeError, ValueError, OSError):
            continue
    return result


def configure(profile: Profile, value: str, store: SecretStore) -> None:
    """新建或轮换同一目标的凭据，切换目标使用新名称。"""
    if not value or not value.isascii() or not value.isprintable() or " " in value:
        raise ValueError("invalid credential")
    root = profile_directory()
    root.mkdir(parents=True, exist_ok=True)
    path = root / (profile.name + ".json")
    if path.exists():
        if read_profile(path) != profile:
            raise ValueError("choose a new profile name")
        store.put(profile.credential, value)
        return
    if store.get(profile.credential) is not None:
        raise ValueError("credential already exists")
    store.put(profile.credential, value)
    try:
        write_json_atomic(path, asdict(profile))
    except Exception:
        store.delete(profile.credential)
        raise


def remove(name: str, store: SecretStore):
    if not name or not all(c in "abcdefghijklmnopqrstuvwxyz0123456789_-" for c in name):
        raise ValueError("invalid profile name")
    path = profile_directory() / (name + ".json")
    profile = read_profile(path)
    store.delete(profile.credential)
    path.unlink()
