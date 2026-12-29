"""
启动辅助：进程启动计时 + C1「上次打开的笔记窗口集合」持久化。

所属层：桌面外壳（native_app）。
上游调用者：main.py（启动计时日志 / 窗口恢复 / 退出保存）。
下游依赖：仅标准库。

为什么单独成文件（CODE-STANDARD R1，<=400 行）：
  main.py 已经负责窗口/热键/服务编排；把"跨进程持久化的小工具"挪出来，
  两边都能一眼读完，也让窗口集合的读写规则只有一处。
"""

from __future__ import annotations

import json
import os
import time
from pathlib import Path

WORKSPACE = Path(os.environ.get("FUSION_WORKSPACE", Path(__file__).resolve().parents[1]))
RUNTIME = WORKSPACE / "native_app" / ".runtime"
WINDOWS_STATE = RUNTIME / "open-windows.json"
MAX_RESTORE_WINDOWS = 20 if os.environ.get("FUSION_DESKTOP_SESSION") else 6  # C1：启动恢复窗口集合的上限
PROCESS_STARTED = time.monotonic()


def elapsed_ms() -> int:
    """从进程启动到现在（毫秒）：启动计时证据用。"""
    return int((time.monotonic() - PROCESS_STARTED) * 1000)


def read_open_window_ids() -> list[str]:
    """读上次退出时打开的笔记窗口 id 列表；坏文件按空处理，不阻塞启动。"""
    try:
        data = json.loads(WINDOWS_STATE.read_text(encoding="utf-8"))
        rows = data.get("ids") if isinstance(data, dict) else None
        return [str(item) for item in rows or []][:MAX_RESTORE_WINDOWS]
    except (OSError, ValueError):
        return []


def write_open_window_ids(ids: list[str]) -> None:
    """原子写回窗口集合；失败只返回 False，不影响关窗退出。"""
    try:
        RUNTIME.mkdir(parents=True, exist_ok=True)
        payload = {"ids": list(ids)[:MAX_RESTORE_WINDOWS], "updatedAt": time.strftime("%Y-%m-%dT%H:%M:%S")}
        temp = WINDOWS_STATE.with_suffix(".tmp")
        temp.write_text(json.dumps(payload, ensure_ascii=False) + "\n", encoding="utf-8")
        os.replace(temp, WINDOWS_STATE)
    except OSError:
        return
