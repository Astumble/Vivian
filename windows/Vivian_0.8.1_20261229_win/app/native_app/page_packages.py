"""Read declarative resources installed by pip. Never import a plugin module."""
import json
import os
from pathlib import Path
import re
import sysconfig

from vivian_agent.shared.identity import PRODUCT_NAME, R11_NAMESPACE


def locations():
    yield Path(sysconfig.get_path("purelib"))
    if local := os.getenv("LOCALAPPDATA"):
        # A separate pip --target directory, deliberately outside sys.path.
        for namespace in (PRODUCT_NAME, R11_NAMESPACE):
            yield Path(local) / namespace / "Pages"


def installed_pages(root: Path):
    """只匹配两个受支持的包名前缀，后续仍逐项核对版本与页面标识。"""
    for namespace in (PRODUCT_NAME, R11_NAMESPACE):
        prefix = namespace.lower() + "_page"
        for info in sorted(root.glob(prefix + "_*.dist-info")):
            yield info, prefix


def discover(validate, roots=None):
    pages = {}
    for root in locations() if roots is None else roots:
        for info, prefix in installed_pages(root):
            try:
                if info.is_symlink() or info.is_junction() or not info.is_dir():
                    continue
                manifest = info / (prefix + ".json")
                if manifest.is_symlink() or not manifest.is_file() or manifest.stat().st_size > 8192:
                    continue
                with manifest.open("rb") as stream:
                    raw = stream.read(8193)
                if len(raw) > 8192:
                    continue
                page = validate(json.loads(raw.decode("utf8")))
                stem = prefix + "_" + page["id"].replace("-", "_")
                if not re.fullmatch(re.escape(stem + "-" + page["version"]) + r"\.dist-info", info.name):
                    continue
                if page["widgets"]:
                    pages.setdefault(page["id"], page)
            except (OSError, ValueError, RecursionError):
                continue
    return list(pages.values())
