"""
desktop：M8 桌面应用入口（双击 exe -> Tk 控制窗口 + 内服务 + 宿主 + 默认浏览器工作台）。

所属层：应用层（外壳）。
上游调用者：双击 dist/VivianAgent/VivianAgent.exe（PyInstaller onedir）。
下游依赖：desktop_runtime（生命周期）、desktop_window（Tk 窗口）、
          vivian_agent.runtime_host（宿主，打包成 VivianAgentHost.exe）。

为什么是「Tk 控制窗口 + 默认浏览器」：
  pywebview 在 Python 3.14 不可用（pythonnet 不兼容，M6 实测）；
  Electron 需要 npm/node_modules，本机 npm 不在 PATH 且有沙箱安装风险；
  Tauri 需要 Rust（本机无）。
  因此 M8 选 PyInstaller + 浏览器（提示词允许的三选一之一）：
  应用窗口本身是原生 Tk 窗口（双击即开、关窗即退出、单实例、进程可审计），
  工作台 UI 在默认浏览器里打开（同一份 127.0.0.1:18700 服务）。
"""

from __future__ import annotations

import sys
import time
from pathlib import Path

from vivian_agent import desktop_runtime
from vivian_agent.desktop_runtime import APP_VERSION, DEFAULT_HOST_PORT, DEFAULT_PORT, DesktopRuntime
from vivian_agent.desktop_window import DesktopWindowMixin


class _Desktop(DesktopWindowMixin, DesktopRuntime):
    """运行时 + 窗口的组合（两块各自成文件，守住 400 行上限）。"""

    pass


def _hide_console() -> None:
    """打包成 console 版时，双击会闪一个黑窗：启动后立刻隐藏（G1 的实测结论）。"""
    if not getattr(sys, "frozen", False):
        return
    try:
        import ctypes

        hwnd = ctypes.windll.kernel32.GetConsoleWindow()  # type: ignore[attr-defined]
        if hwnd:
            ctypes.windll.user32.ShowWindow(hwnd, 0)  # type: ignore[attr-defined]
    except Exception:  # noqa: BLE001 - 隐藏失败不影响功能
        pass


def _run_host_mode(argv: list[str]) -> int:
    """打包后 exe 的 --host 内部入口：把参数转给 runtime_host。"""
    from vivian_agent import runtime_host

    return runtime_host.main(argv)


def main(argv: list[str] | None = None) -> int:
    """
    入口：解析参数 -> 单实例检查 -> 起服务/宿主 -> 建窗口 -> 主循环。

    参数：
        --port N            内服务端口（默认 18700）
        --host-port N       宿主端口（默认 18893）
        --no-browser        不自动打开浏览器
        --smoke-close-after S  自检：S 秒后自动关窗退出
        --topmost           窗口置顶（截图用）
    """
    args = list(argv) if argv is not None else sys.argv[1:]
    if "--host" not in args:
        _hide_console()
    if "--host" in args:
        rest = [item for item in args if item != "--host"]
        return _run_host_mode(rest)
    port = DEFAULT_PORT
    host_port = DEFAULT_HOST_PORT
    open_browser = True
    smoke_seconds: float | None = None
    topmost = False
    service_only = False
    index = 0
    while index < len(args):
        item = args[index]
        if item == "--port" and index + 1 < len(args):
            port = int(args[index + 1]); index += 2; continue
        if item == "--host-port" and index + 1 < len(args):
            host_port = int(args[index + 1]); index += 2; continue
        if item == "--no-browser":
            open_browser = False; index += 1; continue
        if item == "--topmost":
            topmost = True; index += 1; continue
        if item == "--service-only":
            service_only = True; index += 1; continue
        if item == "--smoke-close-after" and index + 1 < len(args):
            smoke_seconds = float(args[index + 1]); index += 2; continue
        index += 1
    if service_only:
        return _run_service_only(port, host_port)
    try:
        return _run_app(port, host_port, open_browser, smoke_seconds, topmost)
    except Exception as error:  # noqa: BLE001 - 崩了必须留下可读原因（windowed 下没有控制台）
        _crash_log(error)
        raise


def _run_service_only(port: int, host_port: int) -> int:
    """
    只起内服务 + 宿主，不建窗口、不开浏览器（给 Electron 外壳当后端用）。

    生命周期：父进程（Electron）退出时用 taskkill /T 结束整个进程树；
    这里也处理 Ctrl+C / SIGTERM，确保本进程正常结束时先停宿主再停服务。
    """
    import signal

    app = _Desktop(port=port, host_port=host_port, open_browser=False, smoke_seconds=None, topmost=False)
    app.log("service-only-start", version=APP_VERSION, root=str(app.root), port=port, host_port=host_port)
    app.start_service()
    if app.reused_service:
        app.log("service-only-reused-exit", port=port)
        return 0
    app.start_host()
    stopped = {"value": False}

    def _handler(signum: int, _frame: object) -> None:
        """收到退出信号：先停宿主再停服务。"""
        app.log("service-only-signal", signum=signum)
        app.stop_all()
        stopped["value"] = True

    for name in ("SIGINT", "SIGTERM", "SIGBREAK"):
        if hasattr(signal, name):
            try:
                signal.signal(getattr(signal, name), _handler)
            except (ValueError, OSError):
                pass
    try:
        while not stopped["value"]:
            time.sleep(0.5)
    finally:
        app.stop_all()
    return 0


def _crash_log(error: Exception) -> None:
    """把未捕获异常写到 exe 目录（windowed 模式没有控制台，必须落盘才能排障）。"""
    import traceback

    base = Path(sys.executable).resolve().parent if getattr(sys, "frozen", False) else desktop_runtime.resolve_root()
    try:
        target = base / ".m8-desktop"
        target.mkdir(parents=True, exist_ok=True)
        (target / "crash.log").write_text(traceback.format_exc(), encoding="utf-8")
    except OSError:
        pass


def _run_app(port: int, host_port: int, open_browser: bool, smoke_seconds: float | None, topmost: bool) -> int:
    """真正的启动流程（便于统一兜异常）。"""
    app = _Desktop(port=port, host_port=host_port, open_browser=open_browser, smoke_seconds=smoke_seconds, topmost=topmost)
    app.log("app-start", version=APP_VERSION, root=str(app.root), port=port, host_port=host_port, frozen=bool(getattr(sys, "frozen", False)))
    app.start_service()
    if app.reused_service:
        app.log("single-instance-open-browser", url=f"http://127.0.0.1:{port}/")
        if open_browser:
            app.open_workbench()
        app.log("reuse-exit")
        return 0
    app.start_host()
    if open_browser:
        app.open_workbench()
    try:
        window = app.build_window()
        window.mainloop()
    finally:
        app.stop_all()
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))

