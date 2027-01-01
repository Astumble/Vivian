"""
code_fingerprint：旧进程防护的代码指纹（P0-C）。

所属层：应用层（服务）。
上游调用者：service.LocalService.health()、前端顶部红条。
下游依赖：标准库（git rev-parse + 文件 mtime），不引入新依赖。

为什么需要它：
    桌面外壳是常驻进程；改了 .py/.js 后如果没重启，跑的还是旧代码，
    表现为"改了没效果/自动流转不生效"。health 同时给 loaded（启动时）与 disk（当前），
    前端比较两者，不一致就显示红条。
"""

from __future__ import annotations

import datetime
import subprocess
from pathlib import Path

# 改了这些文件就必须重启服务/外壳才生效（与 flows/连线/自动流转直接相关）。
KEY_FILES = (
    "vivian_agent/workbench/flows.py",
    "vivian_agent/workbench/note_actions.py",
    "vivian_agent/ui/routes.py",
    "vivian_agent/ui/app/notes.js",
    "native_app/connections.py",
    "native_app/edge_actions.py",
    "native_app/main.py",
)


def code_mtime(root: Path) -> str:
    """关键文件里最新的 mtime（UTC ISO）；都不存在时返回空串。"""
    newest = 0.0
    for rel in KEY_FILES:
        try:
            source = Path(root) / rel
            if not source.exists():
                source = Path(root) / "src" / rel
            newest = max(newest, source.stat().st_mtime)
        except OSError:
            continue
    if not newest:
        return ""
    stamp = datetime.datetime.fromtimestamp(newest, datetime.timezone.utc)
    return stamp.strftime("%Y-%m-%dT%H:%M:%SZ")


def build_id(root: Path) -> str:
    """当前工作树的 git 短 HEAD；拿不到就返回 unknown（不影响健康检查）。

    注意：必须在服务启动时**只调用一次**（service 缓存），否则每次 /api/health 都会
    启动一个 git 子进程——pythonw 下会在桌面反复弹 cmd 窗口（2026-12-01 踩过）。
    """
    try:
        # CREATE_NO_WINDOW：即使被误调用，也不要弹控制台窗口。
        no_window = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        result = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"],
            cwd=str(root), capture_output=True, text=True, timeout=3, check=False,
            creationflags=no_window,
        )
    except (OSError, subprocess.SubprocessError):
        return "unknown"
    text = (result.stdout or "").strip()
    return text if result.returncode == 0 and text else "unknown"
