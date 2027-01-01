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
from native_app.studio import Studio, project_path
from native_app.clients import install
from native_app.dispatcher import Dispatcher



def _desktop_handler(service, token, options=None):
    from native_app.diagram_tabs import DiagramTabs
    from native_app.live2d.room import Room
    from native_app.director import Director
    from native_app.local_memory import MemoryPanel
    from native_app.conversation import ConversationPanel
    from native_app.plugin_registry import Registry
    from native_app.interaction.host import Host

    studio = Studio(service.workbench)
    def build_tab(path):
        local = LocalService(path, host_url=service.host_url, note_limit=2048, **(options or {}))
        wb = local.workbench
        try:
            local.dispatcher = Dispatcher(wb, install(wb))
            wb.turns.store.recover_interrupted()
            wb.flows.recover_interrupted()
            wb.turns.conversation = ConversationPanel(wb)
            memory = MemoryPanel(wb, active=False)
            return local, {"/desktop/studio": Studio(wb), "/desktop/seats": local.dispatcher,
                           "/desktop/conversation": wb.turns.conversation,
                           "/desktop/memory": memory, "/desktop/inspector/focus": memory.selection}
        except Exception:
            close_workbench(wb)
            raise

    tabs = DiagramTabs(studio, build_tab)
    panels = {"/desktop/studio": tabs, "/desktop/seats": service.dispatcher,
              "/desktop/conversation": ConversationPanel(service.workbench),
              "/desktop/memory": MemoryPanel(service.workbench)}
    panels["/desktop/inspector/focus"] = panels["/desktop/memory"].selection

    class DesktopHandler(_Handler):
        companion = Room(service.workbench.workspace)

        def do_POST(self):
            panels = self.routes
            if self.path in panels:
                data = self._payload()
                if data is not None:
                    handler = panels[self.path]
                    self._dispatch(lambda: handler.request(data))
                return
            if self.path not in ("/desktop/jingyu", "/desktop/plugins"):
                return super().do_POST()
            data = self._payload()
            if data is not None:
                def command():
                    result = self.plugins.request(data, stage=self.path == "/desktop/jingyu")
                    if (self.path == "/desktop/plugins" and data.get("id") == "live2d"
                            and data.get("action") in ("disable", "remove") and result.get("ok")):
                        self.interaction.stop()
                    return result
                self._dispatch(command)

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
            self.routes = panels
            self.service = service
            key = self.headers.get("X-Vivian-Diagram")
            if key is not None:
                self.document = tabs.acquire(key)
                if self.document is None:
                    self._json(dict(ok=False,error="流程图标签已关闭。"), 409)
                    return False
                self.service = self.document.service
                self.routes = self.document.panels
            return True

        def handle_one_request(self):
            self.document = None
            try:
                super().handle_one_request()
            finally:
                if self.document is not None:
                    tabs.release(self.document)

    DesktopHandler.tabs = tabs
    room = DesktopHandler.companion
    DesktopHandler.plugins = Registry(service.workbench.records, room)
    turns = service.workbench.turns
    turns.conversation = panels["/desktop/conversation"]
    turns.motion = room.motion = Director(turns.events, room)
    turns.live2d = room.tool(DesktopHandler.plugins)
    turns.interaction = DesktopHandler.interaction = Host(service.workbench, DesktopHandler.plugins,
                                                         panels["/desktop/memory"])
    room.interaction_host = turns.interaction
    panels["/desktop/interaction"] = turns.interaction
    DesktopHandler.service = service
    return DesktopHandler


def configure_renderer() -> None:
    """Keep native Windows composition. Qt's offscreen plugin needs a software compositor."""
    flags = os.environ.setdefault("QTWEBENGINE_CHROMIUM_FLAGS", "--no-proxy-server --single-process")
    offscreen = os.environ.get("QT_QPA_PLATFORM", "").partition(":")[0] == "offscreen"
    # Disabling composition for every Windows window also forces a full WebGL
    # readback on each embedded stage frame. Retain the explicit fallback.
    setting = os.environ.get("VIVIAN_LIVE2D_SOFTWARE_COMPOSITE")
    software = setting == "1" if setting in ("0", "1") else offscreen
    if software and "--disable-gpu-compositing" not in flags.split():
        os.environ["QTWEBENGINE_CHROMIUM_FLAGS"] = flags + " --disable-gpu-compositing"


def run(*, adapters=None, memory_registry=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--workspace", type=Path,
                        default=None)
    parser.add_argument("--host-port", type=int, default=config.DEFAULT_HOST_PORT)
    parser.add_argument("--port", type=int, default=0)
    parser.add_argument("--compat", action="store_true", help="使用本地单进程兼容渲染")
    args = parser.parse_args()
    if args.compat:
        os.environ["M9_QT_FALLBACK"] = "1"
    target = os.environ.pop("VIVIAN_TARGET_PROJECT", "")
    if target:
        try:
            root = project_path(target)
        except (ValueError, OSError, AttributeError, TypeError):
            return 22
        os.environ["VIVIAN_FLOW_WINDOW"] = "1"
    else:
        root = config.desktop_workspace(args.workspace)
    root.mkdir(parents=True, exist_ok=True)
    lock = QLockFile(str(root / config.DESKTOP_LOCK))
    if not lock.tryLock(0):
        # Distinguish an existing owner from a startup or renderer failure.
        return 20 if lock.error() == QLockFile.LockError.LockFailedError else 21
    # The packaged Qt renderer can exit with code 18 at startup in multiprocess
    # mode. Set the per-process WebEngine options before QApplication is created.
    # Explicit --compat still selects the software fallback in native_app.main.
    configure_renderer()
    token = secrets.token_urlsafe(32)
    # Only the legacy development shell needs the historical host.
    adapters = dict(adapters or {})
    service = LocalService(root, host_url=f"http://127.0.0.1:{args.host_port}", note_limit=2048,
                           adapters=adapters, memory_registry=memory_registry)
    service.dispatcher = Dispatcher(service.workbench, install(service.workbench))
    service.workbench.turns.store.recover_interrupted()
    service.workbench.flows.recover_interrupted()

    DesktopHandler = _desktop_handler(service, token, dict(adapters=adapters, memory_registry=memory_registry))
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
                DesktopHandler.tabs.shutdown()
                service.dispatcher.close()
                DesktopHandler.interaction.close()
                DesktopHandler.companion.close()
                close_workbench(service.workbench)
            finally:
                lock.unlock()

    if os.environ.pop("FUSION_RESTART_COMPAT", "") == "1":
        arguments = sys.argv[1:] if getattr(sys, "frozen", False) else sys.orig_argv[1:]
        subprocess.Popen([sys.executable, *arguments, "--compat"],
                         creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    return result


if __name__ == "__main__":
    raise SystemExit(run())

