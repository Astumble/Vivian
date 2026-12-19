"""强制 PyInstaller 解析 src 下的包，避开根目录兼容入口。"""
from pathlib import Path


def pre_find_module_path(api):
    """只影响 vivian_agent 的查找目录。"""
    api.search_dirs = [str(Path(__file__).resolve().parents[3] / "src")]
