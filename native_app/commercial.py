"""Installed desktop entry. The UI, service and user data have distinct lifetimes."""
import argparse
import os
from vivian_agent import config
import secrets
import sys
import subprocess
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path

from PySide6.QtCore import QLockFile

from vivian_agent.bootstrap.workspace import close_workbench
from vivian_agent.service import LocalService
from vivian_agent.ui.shell import _Handler
from native_app.minimal_adapter import minimal_adapters



def _desktop_handler(service, token):
    from native_app.companion import Companion
    from native_app.director import Director
    from native_app.plugin_registry import Registry

    class DesktopHandler(_Handler):
        companion = Companion()

        def do_POST(self):
            if self.path == "/desktop/providers":
                providers = getattr(service.workbench.flows.adapters.get("minimal"), "providers", None)
                data = self._payload()
                if data is not None:
                    self._dispatch(lambda: providers.request(data) if providers else
                                   dict(ok=False, error="未找到 Minimal，请检查 FUSION_MINIMAL_HOME。"))
                return
            if self.path not in ("/desktop/jingyu", "/desktop/plugins"):
                return super().do_POST()
            data = self._payload()
            if data is not None:
                self._dispatch(lambda: self.plugins.request(data, stage=self.path == "/desktop/jingyu"))

        def parse_request(self):
            if not super().parse_request():
                return False
            host = f"127.0.0.1:{self.server.server_port}"
            origin = self.headers.get("Origin")
            if (self.headers.get("Host") != host or origin not in (None, "http://" + host)
                    or self.headers.get("X-Fusion-Session") != token):
                import logging
                logging.getLogger("pyside").warning("refused request host_match=%s origin_match=%s session_match=%s", self.headers.get("Host") == host, origin in (None, "http://" + host), self.headers.get("X-Fusion-Session") == token)
                self.send_error(403)
                return False
            return True

    room = DesktopHandler.companion
    DesktopHandler.plugins = Registry(service.workbench.records, room)
    turns = service.workbench.turns
    turns.motion = room.motion = Director(turns.events, room)
    DesktopHandler.service = service
    return DesktopHandler


def run(*, adapters=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--workspace", type=Path,
                        default=None)
    parser.add_argument("--host-port", type=int, default=config.DEFAULT_HOST_PORT)
    parser.add_argument("--port", type=int, default=0)
    parser.add_argument("--compat", action="store_true", help="使用本地单进程兼容渲染")
    args = parser.parse_args()
    if args.compat:
        os.environ["M9_QT_FALLBACK"] = "1"
    root = config.desktop_workspace(args.workspace)
    root.mkdir(parents=True, exist_ok=True)
    lock = QLockFile(str(root / config.DESKTOP_LOCK))
    if not lock.tryLock(0):
        # Distinguish an existing owner from a startup or renderer failure.
        return 20 if lock.error() == QLockFile.LockError.LockFailedError else 21
    # The packaged Qt renderer can exit with code 18 at startup in multiprocess
    # mode. Keep the working process model without forcing software compositing.
    # Explicit --compat still selects the software fallback in native_app.main.
    os.environ.setdefault("QTWEBENGINE_CHROMIUM_FLAGS", "--no-proxy-server --single-process")
    token = secrets.token_urlsafe(32)
    os.environ.setdefault("RAVEN_HOME", str(root / "raven-home"))
    adapters = {**minimal_adapters(root), **(adapters or {})}
    service = LocalService(root, host_url=f"http://127.0.0.1:{args.host_port}", note_limit=500, adapters=adapters)
    service.workbench.turns.store.recover_interrupted()
    service.workbench.flows.recover_interrupted()

    DesktopHandler = _desktop_handler(service, token)
    with ThreadingHTTPServer(("127.0.0.1", args.port), DesktopHandler) as server:
        os.environ.update(FUSION_WORKSPACE=str(root), FUSION_DESKTOP_SESSION=token)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            config.bind_service(server.server_port)
            from native_app.main import main
            result = main(DesktopHandler.companion)
        finally:
            try:
                server.shutdown()
                DesktopHandler.companion.close()
                close_workbench(service.workbench)
            finally:
                lock.unlock()

    if os.environ.pop("FUSION_RESTART_COMPAT", "") == "1":
        arguments = sys.argv[1:] if getattr(sys, "frozen", False) else sys.orig_argv[1:]
        subprocess.Popen([sys.executable, *arguments, "--compat"])
    return result


if __name__ == "__main__":
    raise SystemExit(run())

