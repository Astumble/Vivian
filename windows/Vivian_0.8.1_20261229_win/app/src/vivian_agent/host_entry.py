"""
打包入口：独立的宿主 exe（M8 桌面应用的子进程）。

所属层：应用层（外壳）。
为什么单独打包：宿主需要完整 raven 运行时（体积大、import 面广），
把它和 Tk 控制窗口分开打，控制窗口启动快，宿主可独立升级。
"""

from __future__ import annotations

import sys

from vivian_agent.runtime_host import main


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
