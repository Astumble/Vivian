"""Per-turn transport. Execute only the exact arguments previously approved by the host."""

from contextlib import contextmanager
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
import json
import secrets
import socket
import threading


class Receiver(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        server = self.server
        if (
            self.path != "/execute"
            or self.headers.get("Host") != f"127.0.0.1:{server.server_port}"
            or self.headers.get("Origin")
            or self.headers.get("Authorization") != "Bearer " + server.grant
        ):
            return self.send_error(403)
        try:
            size = int(self.headers["Content-Length"])
            if not 0 < size <= 1024:
                return self.send_error(400)
            call = json.loads(self.rfile.read(size))["call"]
            with server.gate:
                fn, op, args = server.bridge.grants.pop(call)
            server.bridge.check()
            result = fn(op, args)
            server.bridge.check()
            if not result.get("ok") and fn is not getattr(server.bridge, "specialist", None):
                return self.send_error(422)
            data = json.dumps(result, ensure_ascii=False, allow_nan=False).encode("utf8")
        except Exception:
            return self.send_error(403)
        self.send_response(200 if result.get("ok") else 422)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


@contextmanager
def transport(bridge):
    conversation = getattr(bridge, "conversation", None)
    status = getattr(bridge, "computer_status", None)
    specialist = getattr(bridge, "specialist", None)
    if not bridge.live and not conversation and not status and not specialist:
        yield {}
        return
    # The SDK needs the address at launch. Reserve it for this turn, but don't
    # listen or start a polling thread until the host approves a local action.
    with ThreadingHTTPServer(("127.0.0.1", 0), Receiver, bind_and_activate=False) as server:
        server.allow_reuse_address = False
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            server.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        server.server_bind()
        server.grant = secrets.token_urlsafe(32)
        server.bridge = bridge
        server.gate = threading.Lock()
        thread = None
        closed = False

        def issue(call, action):
            nonlocal thread
            with server.gate:
                if closed:
                    return False
                if thread is None:
                    server.server_activate()
                    worker = threading.Thread(target=server.serve_forever, args=(0.1,), daemon=True)
                    worker.start()
                    thread = worker
                bridge.grants[call] = action
                return True

        bridge.issue_grant = issue
        try:
            from .specialist import contract
            yield dict(
                VIVIAN_SPECIALIST_SPEC=contract() if specialist else "",
                VIVIAN_STAGE_ENDPOINT=f"http://127.0.0.1:{server.server_port}/execute",
                VIVIAN_STAGE_GRANT=server.grant,
                VIVIAN_INTERACTION="1" if bridge.interaction else "0",
                VIVIAN_CONVERSATION="1" if conversation else "0",
                VIVIAN_STATUS="1" if status else "0",
                VIVIAN_LIVE2D="1" if bridge.live else "0",
            )
        finally:
            with server.gate:
                closed = True
                bridge.issue_grant = None
                bridge.grants.clear()
            if thread is not None:
                server.shutdown()
                thread.join()
