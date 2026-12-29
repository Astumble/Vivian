"""
M11 静默启动入口：给 pythonw.exe 用（没有控制台窗口）。

所属层：桌面外壳（native_app）。
上游调用者：native_app/run-silent.vbs、桌面快捷方式（目标 pythonw.exe）。
下游依赖：native_app.launch（真正的启动逻辑）。

为什么需要它：pythonw.exe 不会自己把工作区根放进 sys.path，也不保证 PYTHONPATH；
这里显式设置后再调用 launch.main()，保证静默启动与 run.cmd 行为一致。
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
os.environ.setdefault("PYTHONPATH", str(ROOT))
os.environ.setdefault("PYTHONUTF8", "1")
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from native_app.launch import main  # noqa: E402 - sys.path 必须先准备好

if __name__ == "__main__":
    raise SystemExit(main())
