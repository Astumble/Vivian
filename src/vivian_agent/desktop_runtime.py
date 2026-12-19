"""
桌面外壳运行时：数据根解析、环境固化、内服务、宿主子进程、日志、健康轮询。

所属层：应用层（外壳）。
上游调用者：desktop.py（Tk 窗口 + main）。
下游依赖：vivian_agent.service（内服务）、vivian_agent.ui.shell（HTTP 处理器）、
          vivian_agent.runtime_host（宿主子进程，M8 单独打包成 VivianAgentHost.exe）。

拆分原因：desktop.py 曾超过 400 行（CODE-STANDARD R1）；窗口与生命周期分开后两边都小。
"""

from __future__ import annotations

import json
import os
import queue
import subprocess
import sys
import threading
import time
import tkinter as tk
import urllib.request
from pathlib import Path
from typing import Any

from vivian_agent.service import LocalService
from vivian_agent.shared.identity import desktop_setting
from vivian_agent.ui import shell

APP_NAME = "VivianAgent 工作台"
APP_VERSION = "M8"
from vivian_agent.config import DEFAULT_PORT, DEFAULT_HOST_PORT, workspace
POLL_MS = 2000


def _now() -> str:
    """UTC 时间串（事件日志用）。"""
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def resolve_root() -> Path:
    """
    解析应用数据根（E4：路径不写死）。

    顺序：VIVIAN_AGENT_HOME 环境变量 -> 打包后 exe 所在目录 -> 源码树工作区根。
    """
    env = desktop_setting("HOME")
    if env:
        return Path(env).resolve()
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return workspace()


def prepare_env(root: Path) -> None:
    """固定运行环境：UTF-8 / PYTHONPATH / RAVEN_HOME（不覆盖用户已有值）。"""
    os.environ.setdefault("PYTHONUTF8", "1")
    existing = os.environ.get("PYTHONPATH")
    os.environ["PYTHONPATH"] = str(root) + (os.pathsep + existing if existing else "")
    if not os.environ.get("RAVEN_HOME"):
        env_home = desktop_setting("RAVEN_HOME")
        candidates = [
            Path(env_home) if env_home else root / "raven" / ".raven-home",
            root / "raven" / ".raven-home",
        ]
        # Electron 壳会把 Python 后端放在 resources/service/VivianAgent（层级较深），
        # 所以再向所有祖先目录找 raven/.raven-home（最多 8 层），兼顾源码树/打包/复制场景。
        for parent in list(root.parents)[:8]:
            candidates.append(parent / "raven" / ".raven-home")
        candidates.append(Path.home() / ".raven")
        for candidate in candidates:
            if (candidate / "config.json").is_file():
                os.environ["RAVEN_HOME"] = str(candidate)
                break

class DesktopRuntime:
    """应用状态与生命周期（窗口只负责显示与按钮）。"""

    def __init__(self, *, port: int, host_port: int, open_browser: bool, smoke_seconds: float | None, topmost: bool) -> None:
        """
        参数：
            port: 内服务端口（默认 18700）。
            host_port: 宿主端口（默认 18893）。
            open_browser: 是否自动打开默认浏览器。
            smoke_seconds: 自动化自检：N 秒后自动关窗（None = 正常交互）。
            topmost: 窗口置顶（截图/演示用）。
        """
        self.root = resolve_root()
        prepare_env(self.root)
        self.port = port
        self.host_port = host_port
        self.open_browser = open_browser
        self.smoke_seconds = smoke_seconds
        self.topmost = topmost
        self.state_dir = self.root / ".m8-desktop"
        try:
            self.state_dir.mkdir(parents=True, exist_ok=True)
        except OSError:
            # 数据根不可写（例如装在 Program Files）：退到用户目录，仍然能跑（E4 的兜底）。
            self.state_dir = Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "vivian-agent"
            self.state_dir.mkdir(parents=True, exist_ok=True)
        self.log_file = self.state_dir / "desktop.log"
        self.server: Any = None
        self.server_thread: threading.Thread | None = None
        self.host_process: subprocess.Popen[Any] | None = None
        self.reused_service = False
        self.reused_host = False
        self.closing = False
        self.last_health: dict[str, Any] = {}
        self.browser_status = "正在打开工作台…"
        self.window: tk.Tk | None = None
        self._health_queue: "queue.Queue[dict[str, Any]]" = queue.Queue()
        self._status_labels: dict[str, tk.StringVar] = {}
        self._log_widget: tk.Text | None = None

    # ---------- 日志 ----------
    def log(self, event: str, **fields: Any) -> None:
        """写一行 JSON 事件（stdout + 文件），自动化断言与排障共用。"""
        record = {"ts": _now(), "event": event, **fields}
        line = json.dumps(record, ensure_ascii=False)
        try:
            with self.log_file.open("a", encoding="utf-8") as handle:
                handle.write(line + "\n")
        except OSError:
            pass
        # windowed 打包下 sys.stdout 可能是 None：print 会抛异常，必须防住。
        try:
            if sys.stdout is not None:
                print(line, flush=True)
        except Exception:  # noqa: BLE001
            pass
        if self._log_widget is not None:
            try:
                self._log_widget.insert("end", line + "\n")
                self._log_widget.see("end")
            except tk.TclError:
                pass

    # ---------- 服务 ----------
    def service_alive(self) -> bool:
        """内服务是否已在跑（E3 单实例判断）。"""
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{self.port}/api/health", timeout=1.5) as response:
                return response.status == 200
        except Exception:  # noqa: BLE001
            return False

    def host_alive(self) -> bool:
        """宿主是否已在跑。"""
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{self.host_port}/health", timeout=1.5) as response:
                return response.status == 200 and bool(json.loads(response.read().decode("utf-8")).get("ok"))
        except Exception:  # noqa: BLE001
            return False

    def start_service(self) -> None:
        """起内服务（已有实例则复用，不重复起；M6 不变式：不杀外部进程）。"""
        self.reused_service = self.service_alive()
        if self.reused_service:
            self.log("service-reused", port=self.port)
            return
        service = LocalService(self.root, host_url=f"http://127.0.0.1:{self.host_port}")
        handler = type("BoundHandler", (shell._Handler,), {"service": service})
        server = shell.ThreadingHTTPServer(("127.0.0.1", self.port), handler)
        self.server = server
        self.server_thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.2}, daemon=True)
        self.server_thread.start()
        self.log("service-ready", port=self.port, url=f"http://127.0.0.1:{self.port}/")

    def start_host(self) -> None:
        """拉起宿主（子进程）：已在跑就复用；没有 Python/raven 时优雅降级为离线。"""
        self.reused_host = self.host_alive()
        if self.reused_host:
            self.log("host-reused", port=self.host_port)
            return
        command = self._host_command()
        if command is None:
            self.log("host-unavailable", reason="找不到可用的 Python/raven，工作台会以宿主离线模式运行")
            return
        host_log = (self.state_dir / "host.log").open("a", encoding="utf-8")
        env = dict(os.environ)
        env.setdefault("PYTHONUTF8", "1")
        env["PYTHONPATH"] = str(self.root) + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
        try:
            self.host_process = subprocess.Popen(command, cwd=str(self.root), env=env, stdout=host_log, stderr=subprocess.STDOUT)
        except OSError as error:
            self.log("host-start-failed", error=f"{type(error).__name__}: {error}")
            return
        self.log("host-started", pid=self.host_process.pid, port=self.host_port, command=command[:3])

    def _host_command(self) -> list[str] | None:
        """决定用什么命令起宿主（打包后优先外部 venv，其次自身 --host 内部入口）。"""
        env_python = desktop_setting("PYTHON")
        if env_python and Path(env_python).is_file():
            return [env_python, "-m", "vivian_agent.runtime_host", "--port", str(self.host_port)]
        if not getattr(sys, "frozen", False):
            return [sys.executable, "-m", "vivian_agent.runtime_host", "--port", str(self.host_port)]
        app_dir = Path(sys.executable).resolve().parent
        sibling_host = app_dir / "VivianAgentHost.exe"
        if sibling_host.is_file():
            return [str(sibling_host), "--port", str(self.host_port)]
        # onedir 打包的宿主必须带自己的 _internal：默认放在 dist/VivianAgentHost/ 下。
        host_dir = app_dir.parent / "VivianAgentHost" / "VivianAgentHost.exe"
        if host_dir.is_file():
            return [str(host_dir), "--port", str(self.host_port)]
        bundled_python = self.root / "raven" / ".venv" / "Scripts" / "python.exe"
        if bundled_python.is_file():
            return [str(bundled_python), "-m", "vivian_agent.runtime_host", "--port", str(self.host_port)]
        # 打包后的 exe 自身带 --host 入口；如果构建时没打进去，子进程会立刻报错，宿主保持离线。
        return [sys.executable, "--host", "--port", str(self.host_port)]

    def stop_all(self) -> None:
        """关窗顺序：先停宿主，再停内服务（E2）。"""
        if self.closing:
            return
        self.closing = True
        if self.host_process is not None and self.host_process.poll() is None:
            self.host_process.terminate()
            try:
                self.host_process.wait(timeout=10)
            except Exception:  # noqa: BLE001
                self.host_process.kill()
            self.log("host-stopped", pid=self.host_process.pid)
        if self.server is not None:
            try:
                self.server.shutdown()
                self.server.server_close()
            except Exception:  # noqa: BLE001
                pass
            self.log("service-stopped", port=self.port)
        elif self.reused_service:
            self.log("service-left-running", port=self.port, reason="复用外部实例，不停止别人的进程")
        if self.smoke_seconds is not None:
            self.log("smoke-exit")
        if self.window is not None:
            try:
                self.window.destroy()
            except tk.TclError:
                pass

    # ---------- 健康轮询 ----------
    def poll_once(self) -> None:
        """刷新服务与宿主状态（后台线程调用，结果放 last_health）。"""
        health: dict[str, Any] = {"service": self.service_alive(), "host": False, "turns": 0, "in_flight": 0}
        if health["service"]:
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{self.port}/api/health", timeout=2) as response:
                    payload = json.loads(response.read().decode("utf-8"))
                host = payload.get("host") or {}
                health["host"] = bool(host.get("ok"))
                health["turns"] = host.get("turns_served") or 0
                health["in_flight"] = host.get("in_flight") or 0
                health["engine"] = host.get("serving")
            except Exception as error:  # noqa: BLE001
                health["error"] = f"{type(error).__name__}: {error}"
        self.last_health = health


