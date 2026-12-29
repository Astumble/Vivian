"""Per-turn transport. Execute only the exact arguments previously approved by the host."""

from contextlib import contextmanager
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
import json
import secrets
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
            fn, op, args = server.bridge.grants.pop(call)
            server.bridge.check()
            result = fn(op, args)
            server.bridge.check()
            if not result.get("ok"):
                return self.send_error(422)
            data = json.dumps(result, ensure_ascii=False, allow_nan=False).encode("utf8")
        except Exception:
            return self.send_error(403)
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


@contextmanager
def transport(bridge):
    if not bridge.live:
        yield {}
        return
    with ThreadingHTTPServer(("127.0.0.1", 0), Receiver) as server:
        server.grant = secrets.token_urlsafe(32)
        server.bridge = bridge
        thread = threading.Thread(target=server.serve_forever, args=(0.1,), daemon=True)
        thread.start()
        try:
            yield dict(
                VIVIAN_STAGE_ENDPOINT=f"http://127.0.0.1:{server.server_port}/execute",
                VIVIAN_STAGE_GRANT=server.grant,
                VIVIAN_INTERACTION="1" if bridge.interaction else "0",
            )
        finally:
            server.shutdown()
            thread.join()
            bridge.grants.clear()
