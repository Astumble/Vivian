"""
shell：桌面外壳（本地服务 + Edge --app / 默认浏览器窗口）。

所属层：应用层（外壳）。
上游调用者：run.cmd（无参）、python -m vivian_agent.ui.shell。
下游依赖：service.py（内服务）、routes.py（HTTP 路由表）、标准库 http.server。

为什么是 Edge --app 而不是 pywebview（M6 阶段 0 实测）：
  pywebview 需要 pythonnet，而 pythonnet 需要 .NET 6/8 运行时；
  Edge --app 零新依赖、窗口无地址栏，是 M6 采用的兜底方案。
M7 补充：本机 Edge --app + 独立 profile 偶发白屏（用户已确认），
  因此新增 --browser 用默认浏览器打开（稳定、但关标签页不会自动退出进程）。

生命周期：
  启动 -> 检查 18700 是否已有实例（有则复用）-> 否则起 HTTP 服务 ->
  后台拉起宿主（18893，不阻塞开窗）-> 拉起窗口 -> 用户关窗后停服务（不残留进程）。
"""

from __future__ import annotations

from vivian_agent.shared.failures import failure_payload

import json
import os
import subprocess
import sys
import threading
import time
import urllib.request
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from vivian_agent.bootstrap.workspace import close_workbench
from vivian_agent.service import LocalService
from vivian_agent.ui import routes
from vivian_agent.presentation import v1

from vivian_agent import config

PORT = config.DEFAULT_PORT
UI_DIR = Path(__file__).resolve().parent
EDGE = Path(r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe")
HOST_PORT = config.DEFAULT_HOST_PORT
HOST_URL = f"http://127.0.0.1:{HOST_PORT}"
HOST_READY_TIMEOUT_S = 90.0


def _already_running(port: int = PORT) -> bool:
    """指定端口上是否已有本服务（复用已有实例，避免双开）。"""
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/health", timeout=2) as resp:
            return resp.status == 200
    except Exception:  # noqa: BLE001
        return False


def _host_alive() -> bool:
    """运行时宿主（runtime_host，18893）是否已在跑且健康。"""
    try:
        with urllib.request.urlopen(f"{HOST_URL}/health", timeout=2) as resp:
            return resp.status == 200 and bool(json.loads(resp.read().decode("utf-8")).get("ok"))
    except Exception:  # noqa: BLE001
        return False


def _ensure_host(workspace: Path, *, wait: bool = True) -> "subprocess.Popen[Any] | None":
    """
    确保运行时宿主在跑：已在跑就复用，没在跑就以子进程拉起。

    参数：
        workspace: 工作区根（子进程 cwd，也是 PYTHONPATH 的基）。
        wait: True 时阻塞直到 /health 就绪（自动化用）；False 只 spawn（桌面模式）。

    返回：
        我们启动的宿主进程；外部已在跑时返回 None（退出时不去杀别人的进程）。
    """
    if _host_alive():
        print(json.dumps({"event": "host-reused", "port": HOST_PORT}))
        return None
    env = dict(os.environ)
    env.setdefault("PYTHONUTF8", "1")
    env["PYTHONPATH"] = str(workspace) + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
    log_path = workspace / ".m4" / "host-m6.log"
    log_path.parent.mkdir(parents=True, exist_ok=True)
    handle = log_path.open("a", encoding="utf-8")
    process = subprocess.Popen(
        [sys.executable, "-m", "vivian_agent.runtime_host", "--port", str(HOST_PORT)],
        cwd=str(workspace), env=env, stdout=handle, stderr=subprocess.STDOUT,
    )
    print(json.dumps({"event": "host-started", "pid": process.pid, "port": HOST_PORT}))
    if not wait:
        return process
    deadline = time.time() + HOST_READY_TIMEOUT_S
    while time.time() < deadline:
        if process.poll() is not None:
            print(json.dumps({"event": "host-exited", "code": process.returncode}))
            return None
        if _host_alive():
            print(json.dumps({"event": "host-ready", "port": HOST_PORT}))
            return process
        time.sleep(0.5)
    print(json.dumps({"event": "host-timeout", "timeout_s": HOST_READY_TIMEOUT_S}))
    return process


def _stop_host(process: "subprocess.Popen[Any] | None") -> None:
    """停掉我们自己启动的宿主（外部复用来的不动）。"""
    if process is None or process.poll() is not None:
        return
    process.terminate()
    try:
        process.wait(timeout=15)
    except Exception:  # noqa: BLE001
        process.kill()
    print(json.dumps({"event": "host-stopped"}))


class _Handler(BaseHTTPRequestHandler):
    """极薄 HTTP 层：静态白名单走文件，其余全部交给 routes.py。"""

    service: LocalService  # 由 serve() 注入

    def parse_request(self) -> bool:
        """浏览器外壳和桌面入口都只接受同源回环请求。"""
        if not super().parse_request():
            return False
        host = f"127.0.0.1:{self.server.server_port}"
        if (self.headers.get_all("Host") != [host]
                or self.headers.get_all("Origin") not in (None, ["http://" + host])
                or self.headers.get("Sec-Fetch-Site") not in (None, "none", "same-origin")
                or self.headers.get("Transfer-Encoding") is not None
                or len(self.headers.get_all("Content-Length", [])) > 1
                or (self.command in {"POST", "PATCH", "DELETE"} and self.headers.get("Content-Length", "0") != "0"
                    and self.headers.get_content_type() != "application/json")):
            self.send_error(403)
            return False
        return True

    def log_message(self, fmt: str, *args: Any) -> None:  # noqa: D401
        """安静：日志走外壳输出，不在 stderr 刷屏。"""
        return

    def _write(self, body: bytes) -> bool:
        """
        写响应体；连接已被对端断开时静默返回 False。

        为什么必须吞掉这几种异常：浏览器/桌面外壳在刷新、切页、关窗口时会提前断开 TCP，
        此时 write 抛 BrokenPipeError/ConnectionResetError 是**正常现象**，不是服务故障；
        不吞掉的话 http.server 会把完整栈打到 stderr，日志被噪声淹没（M9 顺手修）。
        """
        try:
            self.wfile.write(body)
            return True
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            return False

    def _send_bytes(self, body: bytes, content_type: str, status: int = 200) -> None:
        """发原始字节（静态文件用）。"""
        self.send_response(status)
        self.send_header("content-type", content_type + "; charset=utf-8")
        self.send_header("content-length", str(len(body)))
        self.send_header("cache-control", "no-store")  # 开发期改前端立刻生效，避免旧缓存
        self.end_headers()
        self._write(body)

    def _json(self, payload: dict[str, Any], status: int = 200) -> None:
        """发 JSON（业务失败也是 200 + ok:false，与 M6 契约一致）。"""
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("content-type", "application/json; charset=utf-8")
        self.send_header("content-length", str(len(body)))
        self.end_headers()
        self._write(body)

    def _static(self, asset: tuple[str, str]) -> None:
        """返回 ui/ 白名单里的静态文件。"""
        name, content_type = asset
        file = UI_DIR / name
        if not file.is_file():
            self._json({"ok": False, "error": "not found"}, 404)
            return
        self._send_bytes(file.read_bytes(), content_type)

    def _payload(self) -> dict[str, Any] | None:
        """读请求体 JSON；解析失败返回 None（已回 400）。"""
        length = int(self.headers.get("content-length") or 0)
        if not length:
            return {}
        try:
            payload = json.loads(self.rfile.read(length).decode("utf-8"))
        except ValueError:
            self._json({"ok": False, "error": "invalid json"}, 400)
            return None
        return payload if isinstance(payload, dict) else {}

    def _dispatch(self, call: Any) -> None:
        """统一 try/except：任何异常都变成 ok:false，面板不许白屏（M6 契约 §1.3）。"""
        try:
            payload = call()
        except Exception as error:  # noqa: BLE001 - 路由层兜底
            self._json(failure_payload("request", error), 500)
            return
        # 对端断开是正常现象（刷新/关窗），不是业务错误：只静默丢弃，不写 500 再抛一次。
        if not isinstance(payload, dict):
            self._json({"ok": False, "error": "路由返回值不是 JSON 对象"}, 500)
            return
        self._json(payload)

    def do_GET(self) -> None:  # noqa: N802
        if v1.handle(self):
            return
        """GET：静态文件优先，其次 /api/*。"""
        asset = routes.static_asset(self.path)
        if asset is not None:
            try:
                self._static(asset)
            except Exception as error:  # noqa: BLE001 - 静态文件读失败也不许把连接挂死
                self._json(failure_payload("static", error), 500)
            return
        self._dispatch(lambda: routes.handle_get(self.service, self.path))

    def do_POST(self) -> None:  # noqa: N802
        if v1.handle(self):
            return
        """POST：写操作（含 M7 笔记/箭头/方框/数据流）。"""
        payload = self._payload()
        if payload is None:
            return
        self._dispatch(lambda: routes.handle_post(self.service, self.path, payload))

    def do_PATCH(self) -> None:  # noqa: N802
        if v1.handle(self):
            return
        """PATCH：笔记内容/布局、箭头、方框更新。"""
        payload = self._payload()
        if payload is None:
            return
        self._dispatch(lambda: routes.handle_patch(self.service, self.path, payload))

    def do_DELETE(self) -> None:  # noqa: N802
        if v1.handle(self):
            return
        """DELETE：删笔记/箭头（真实删除，不做软删）。"""
        self._dispatch(lambda: routes.handle_delete(self.service, self.path))


def _launch_window(url: str, *, browser: bool) -> "subprocess.Popen[Any] | None":
    """
    打开窗口：--browser 用默认浏览器（稳定），否则用 Edge --app（M6 方案）。

    返回：
        Edge 进程句柄（默认浏览器无法跟踪进程，返回 None）。
    """
    if browser:
        webbrowser.open(url)
        print(json.dumps({"event": "window-opened", "pid": None, "mode": "default-browser"}))
        return None
    profile = config.workspace() / ".m6-edge-profile"
    process = subprocess.Popen(
        [
            str(EDGE),
            f"--app={url}",
            f"--user-data-dir={profile}",
            # 本机系统代理会把 127.0.0.1 也当外网转发 => 页面白屏；app 窗口只访问本机，直接禁代理。
            "--proxy-server=direct://",
            "--proxy-bypass-list=*",
            "--no-first-run",
            "--no-default-browser-check",
        ],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    print(json.dumps({"event": "window-opened", "pid": process.pid, "mode": "edge-app"}))
    return process


def serve(*, open_window: bool = True, browser: bool = False, port: int = PORT) -> int:
    """
    启动内服务（必要时），可选拉起窗口，关窗后退出。

    参数：
        open_window: False 时只起服务（自动化/自检用）。
        browser: True 用默认浏览器打开（Edge --app 白屏时的稳定方案）。
        port: 监听端口（默认 18700；隔离验证时可换端口，避免碰用户正在用的实例）。

    返回：
        进程退出码。
    """
    if _already_running(port):
        print(json.dumps({"event": "service-reused", "port": port}))
        return _wait_for_window(port, browser) if open_window else 0

    workspace = config.workspace()
    service = LocalService(workspace)
    host_process = None
    server = None
    thread = None
    try:
        handler = type("BoundHandler", (_Handler,), {"service": service})
        server = ThreadingHTTPServer(("127.0.0.1", port), handler)
        thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.2}, daemon=True)
        thread.start()
        print(json.dumps({"event": "service-ready", "port": port, "url": f"http://127.0.0.1:{port}/"}))
        host_process = _ensure_host(workspace, wait=False)
        return _wait_for_window(port, browser) if open_window else _wait_for_exit(None)
    finally:
        if server is not None:
            if thread is not None and thread.is_alive():
                server.shutdown()
            server.server_close()
        close_workbench(service.workbench)
        _stop_host(host_process)
        print(json.dumps({"event": "service-stopped"}))


def _wait_for_window(port: int, browser: bool) -> int:
    if not browser and not EDGE.is_file():
        print(json.dumps({"event": "shell-missing", "edge": str(EDGE), "hint": "用 --browser 走默认浏览器"}))
        return 2
    return _wait_for_exit(_launch_window(f"http://127.0.0.1:{port}/", browser=browser))


def _wait_for_exit(window) -> int:
    try:
        if window is not None:
            window.wait()
        else:
            # 默认浏览器无法跟踪关闭事件：进程保持服务，Ctrl+C 退出（文档已注明）。
            while True:
                time.sleep(1.0)
    except KeyboardInterrupt:
        pass
    return 0


def main(argv: list[str] | None = None) -> int:
    """入口：--serve-only 只起服务；--browser 用默认浏览器；--port N 换端口（隔离验证用）。"""
    arguments = list(argv) if argv is not None else sys.argv[1:]
    port = PORT
    if "--port" in arguments:
        index = arguments.index("--port")
        try:
            port = int(arguments[index + 1])
        except (IndexError, ValueError):
            print(json.dumps({"event": "bad-port", "argv": arguments}))
            return 2
    return serve(open_window="--serve-only" not in arguments, browser="--browser" in arguments, port=port)


if __name__ == "__main__":
    raise SystemExit(main())
