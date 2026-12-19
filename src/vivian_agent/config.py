"""启动配置由入口传入，供服务、命令行和桌面读取。"""
import os
import sys
import tomllib
from vivian_agent.shared.identity import R11_PREFIX, WORKBENCH_DIR as WORKBENCH_DIR, user_area
from pathlib import Path

APP_ROOT = Path(__file__).resolve().parents[1]
if APP_ROOT.name == "src":
    APP_ROOT = APP_ROOT.parent
if getattr(sys, "frozen", False):
    APP_ROOT = Path(sys.executable).resolve().parent
CONFIG = APP_ROOT / "fusion.toml"
SETTINGS = tomllib.loads(CONFIG.read_text("utf8")) if CONFIG.is_file() else {}
DEFAULT_PORT = int(os.environ.get("M9_SERVICE_PORT") or SETTINGS.get("port", 18700))
DEFAULT_HOST_PORT = int(os.environ.get("FUSION_HOST_PORT") or SETTINGS.get("host_port", 18893))
HOST_URL = f"http://127.0.0.1:{DEFAULT_HOST_PORT}"
SERVICE_URL = f"http://127.0.0.1:{DEFAULT_PORT}"


def workspace(explicit: Path | None = None, default: Path = APP_ROOT) -> Path:
    """显式选择优先，以应用目录解析配置内相对路径，绝不静默改选项目。"""
    if explicit is not None:
        return explicit.resolve()
    raw = os.environ.get("FUSION_WORKSPACE") or SETTINGS.get("workspace")
    if raw:
        return (APP_ROOT / raw).resolve()
    return default.resolve()

DESKTOP_LOCK = ".desktop.lock"


def desktop_workspace(explicit: Path | None) -> Path:
    """桌面默认使用用户目录，显式指定和开发配置沿用统一优先级。"""
    fallback = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData/Local")
    return workspace(explicit, user_area(fallback, "Workspace"))


def minimal_paths() -> tuple[Path, Path]:
    """只从应用配置与启动环境获取程序路径，不从打开的用户项目加载可执行文件。"""
    legacy_home = "D:/Model/minimal_agent"
    external = Path("D:/Tools/vivian-raven/.venv/Scripts/python.exe")
    legacy_python = Path("D:/Tools") / f"{R11_PREFIX}-agent" / "raven/.venv/Scripts/python.exe"
    packaged_python = external if external.is_file() else legacy_python
    fallback = packaged_python if getattr(sys, "frozen", False) else sys.executable
    home = os.environ.get("FUSION_MINIMAL_HOME") or SETTINGS.get("minimal_home", legacy_home)
    python = os.environ.get("FUSION_MINIMAL_PYTHON") or SETTINGS.get("minimal_python", fallback)
    return (APP_ROOT / home).resolve(), (APP_ROOT / python).resolve()


def bind_service(port: int) -> None:
    """桌面监听随机端口后公布实际地址，保持同一进程内的配置一致。"""
    global DEFAULT_PORT, SERVICE_URL
    DEFAULT_PORT = port
    SERVICE_URL = f"http://127.0.0.1:{port}"
    os.environ["M9_SERVICE_PORT"] = str(port)
