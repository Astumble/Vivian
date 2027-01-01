"""Loopback read-only model server. Commands come exclusively from the host."""

import json
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Condition, Thread, Lock
from functools import lru_cache
from urllib.parse import unquote, urlsplit

from .profile import home
from .learning import ACTIONS
from .results import Results

WEB = Path(__file__).parent
VENDORS = ("pixi.min.js", "live2dcubismcore.min.js", "cubism4.colors.min.js")


@lru_cache(maxsize=6)
def texture(path, modified, limit=2048):
    """Limit the resident texture size in both Qt surfaces, keeping source files intact."""
    from PySide6.QtCore import QBuffer, QIODevice, Qt
    from PySide6.QtGui import QImageReader

    reader = QImageReader(str(path))
    size = reader.size()
    if not size.isValid() or max(size.width(), size.height()) <= limit:
        return path.read_bytes()
    reader.setScaledSize(size.scaled(limit, limit, Qt.KeepAspectRatio))
    pixels = reader.read()
    buf = QBuffer()
    buf.open(QIODevice.WriteOnly)
    if pixels.isNull() or not pixels.save(buf, "PNG", 95):
        return path.read_bytes()
    return bytes(buf.data())


class StageServer(ThreadingHTTPServer):
    def service_actions(self) -> None:
        with self.stage.change:
            self.stage.results.expire()


class Stage:
    def __init__(self, profile, pet_visible=lambda: False):
        self.change = Condition()
        self.pet_visible = pet_visible
        self.paused = False
        self.results = Results()
        self.texture_lock = Lock()
        self.profile = profile
        import secrets

        self.key = secrets.token_urlsafe(32)
        self.quality = 4096
        self.cues = {}
        self.revision = 0
        self.smooth = True
        self.generation = 0
        self.packet = {"seq": 0, "generation": 0, "model": profile["model"], "duration": 0}
        self.clients = {}
        self.closed = False
        self.server = StageServer(("127.0.0.1", 0), Handler)
        self.server.stage = self
        self.port = self.server.server_port
        Thread(target=self.server.serve_forever, args=(0.1,), daemon=True).start()

    def attend(self, source: str, tag: str, reaction: dict | None = None) -> None:
        with self.change:
            if self.closed or (self.paused and tag):
                return
            self.revision += 1
            now = time.time()
            self.cues = {k:v for k,v in self.cues.items() if v["until"]>now}
            self.results.finish(source)
            if tag:
                cue = dict(tag=tag, started=now, until=now+(2.6 if source=="draft" else 0.9))
                if reaction:
                    name = reaction.get("action")
                    length = reaction["duration"]
                    opid = reaction.get("opid", 0)
                    receipt = self.results.dispatch(source, name, self.packet["seq"], self.pet_visible(), length, opid)
                    if name in ACTIONS:
                        cue["action"] = ACTIONS.index(name)
                    cue.update(opid=opid, frames=reaction["frames"], duration=length,
                               receipt=receipt, until=now+length)
                self.cues[source] = cue
            else:
                self.cues.pop(source, None)
            self.change.notify_all()

    def rendered(self, row: dict) -> bool:
        with self.change:
            if (self.closed or row.get("model") != self.profile["model"]
                    or type(row.get("generation")) is not int or row["generation"] != self.generation):
                return False
            return self.results.acknowledge(row)

    def load(self, profile):
        with self.change:
            self.cues.clear()
            self.generation += 1
            self.profile = profile
            self.clients.clear()
            self.publish()
            self.results.last = {}

    def publish(self, duration=0, started=None, *, chosen=None, keep_motion=False, **payload):
        with self.change:
            seq = self.packet["seq"] + 1
            receipt = self.results.replace_packet(seq, keep_motion)
            self.cues.clear()
            self.packet = dict(
                seq=seq,
                generation=self.generation,
                model=self.profile["model"],
                started=started or time.time(),
                duration=duration,
                **payload,
            )
            if receipt:
                self.packet["receipt"] = receipt
            elif chosen or payload.get("opid"):
                self.packet["receipt"] = self.results.dispatch(
                    "motion", chosen, self.packet["seq"], self.pet_visible(), duration, payload.get("opid", 0)
                )
            self.change.notify_all()
            return self.packet.copy()

    def live(self):
        with self.change:
            return {k: v for k, v in self.clients.items() if time.monotonic() - v["seen"] < 5}

    def close(self):
        with self.change:
            self.closed = True
            self.results.clear()
            self.change.notify_all()
        self.server.shutdown()
        self.server.server_close()


class Handler(BaseHTTPRequestHandler):
    disable_nagle_algorithm = True

    def log_message(self, *args):
        pass

    def accept(self):
        self.stage = self.server.stage
        host = f"127.0.0.1:{self.stage.port}"
        return (
            self.headers.get("Host") == host
            and self.headers.get("Origin") in (None, "http://" + host)
            and self.headers.get("X-Vivian-Stage") == self.stage.key
        )

    def reply(self, data, mime="application/json"):
        if not isinstance(data, bytes):
            data = json.dumps(data, allow_nan=False).encode()
        self.send_response(200)
        self.send_header("Content-Type", mime)
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if not self.accept():
            return self.send_error(403)
        try:
            url = urlsplit(self.path)
            name = unquote(url.path[1:])
            with self.stage.change:
                profile, generation = self.stage.profile, self.stage.generation
            if name == "event":
                with self.stage.change:
                    self.stage.change.wait_for(
                        lambda: self.stage.closed or str(self.stage.packet["seq"]) != url.query.split("-")[0]
                        or "-" in url.query and url.query.split("-")[-1] != str(self.stage.revision), timeout=10
                    )
                    now = time.time()
                    packet = dict(self.stage.packet, revision=self.stage.revision,
                                  smooth=self.stage.smooth, cues={k:v for k,v in self.stage.cues.items()
                                  if v["until"]>now})
                return self.reply(packet)
            if name == "info":
                return self.reply(dict(model=profile["model"], ranges=profile["ranges"], generation=generation, quality=self.stage.quality))
            if name == "avatar.model3.json":
                return self.reply(profile["manifest"])
            if name in profile["assets"]:
                asset = profile["assets"][name]
                if name.endswith(".png"):
                    with self.stage.texture_lock:
                        data = texture(asset, asset.stat().st_mtime_ns, self.stage.quality)
                    return self.reply(data, "image/png")
                return self.reply(asset.read_bytes(), "application/octet-stream")
            if name in VENDORS:
                return self.reply((home() / "web/vendor" / name).read_bytes(), "text/javascript")
            if name in ("pet.html", "player.js", "link.js"):
                mime = "text/html; charset=utf-8" if name.endswith(".html") else "text/javascript"
                return self.reply((WEB / name).read_bytes(), mime)
            self.send_error(404)
        except ConnectionError:
            pass
        except OSError:
            self.send_error(404)

    def do_POST(self):
        if not self.accept() or self.path not in ("/beat", "/rendered"):
            return self.send_error(403)
        try:
            size = int(self.headers["Content-Length"])
            if not 1 <= size <= 4096:
                return self.send_error(400)
            row = json.loads(self.rfile.read(size))
            if not isinstance(row, dict):
                return self.send_error(400)
            if self.path == "/rendered":
                return self.reply(dict(accepted=self.stage.rendered(row)))
            with self.stage.change:
                if (
                    row["view"] not in ("panel", "pet")
                    or row["model"] != self.stage.profile["model"]
                    or row.get("generation") != self.stage.generation
                ):
                    return self.send_error(409)
                if type(row.get("frames")) is not int or row["frames"] < 0:
                    return self.send_error(400)
                previous = self.stage.clients.get(row["view"])
                now = time.monotonic()
                last = previous.get("advanced", now) if previous and previous["frames"] == row["frames"] else now
                self.stage.clients[row["view"]] = dict(row, seen=now, advanced=last)
            self.reply({})
        except ConnectionError:
            pass
        except ValueError, KeyError, TypeError:
            self.send_error(400)
