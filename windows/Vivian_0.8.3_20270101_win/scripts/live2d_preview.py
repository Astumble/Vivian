"""Isolated local preview. Does not configure a model account or touch the default workspace."""

import os
from pathlib import Path
import sys
import shutil

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "app")]
demo = ROOT / "reports/live2d/demo"
work = demo / "workspace"
sample = ROOT / "reports/live2d/assembly/workspace/VivianLive2D/characters/sample"
target = work / "VivianLive2D/characters/sample"
if not target.exists() and sample.is_dir():
    if any(p.is_symlink() or p.is_junction() for p in sample.rglob("*")):
        raise ValueError("测试角色目录不能包含链接")
    if any(p.is_symlink() or p.is_junction() for p in target.parents if p != ROOT and ROOT in p.parents):
        raise ValueError("演示目录不能包含链接")
    shutil.copytree(sample, target)
os.environ.update(
    VIVIAN_HOME=str(demo / "data"),
    FUSION_WORKSPACE=str(work),
    VIVIAN_LEARN="0",
    VIVIAN_API_KEY="",
    VIVIAN_BASE_URL="http://127.0.0.1:1",
    VIVIAN_LIVE2D_PREVIEW="1",
    VIVIAN_FLOW_WINDOW="1",
)
os.environ.pop("VIVIAN_TARGET_PROJECT", None)
import desktop
from native_app import personal

personal.PROFILE = demo / "preview-profile.json"

sys.argv = [sys.argv[0], "--offline-test"]
raise SystemExit(desktop.main())
