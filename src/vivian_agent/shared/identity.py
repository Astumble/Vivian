"""桌面与存储共用的身份规则。沿用 R11 数据格式前缀，只在原目录存在时复用。"""
import os
from pathlib import Path

PRODUCT_NAME = "VivianAgent"
WORKBENCH_DIR = ".fusion-workbench"
# R11 的 Windows 配置目录、凭据域、页面清单均由工作区格式前缀加 Agent 构成。
R11_PREFIX = WORKBENCH_DIR[1:].split("-", 1)[0]
R11_NAMESPACE = R11_PREFIX.capitalize() + "Agent"


def desktop_setting(key: str) -> str | None:
    """兼容此前桌面启动环境中的 HOME、RAVEN_HOME 和 PYTHON 设置。"""
    return os.getenv("VIVIAN_AGENT_" + key) or os.getenv(R11_PREFIX.upper() + "_AGENT_" + key)


def user_area(base: Path, area: str) -> Path:
    """新旧目录并存时优先当前版本，不合并或移动任何用户文件。"""
    current = base / PRODUCT_NAME / area
    previous = base / R11_NAMESPACE / area
    return previous if not current.exists() and previous.is_dir() else current
