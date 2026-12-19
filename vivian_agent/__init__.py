"""保留根目录 python -m vivian_agent 入口，源码统一从 src 加载。"""
from pathlib import Path

__path__ = [str(Path(__file__).resolve().parents[1] / "src" / "vivian_agent")]
from vivian_agent.build_info import __version__ as __version__  # noqa: E402
