"""Own the dedicated renderer and serialize commands separately from the UI thread."""
import ctypes
import json
from queue import Empty, Queue
from threading import RLock, Thread

from native_app import companion_host

STAGE_PORT = None
STAGE_KEY = b""


def _reader(proc, queue):
    try:
        for line in proc.stdout:
            queue.put(json.loads(line))
    except (ValueError, OSError):
        pass
    finally:
        queue.put(None)


class Companion:
    def __init__(self):
        self.lock = RLock()
        self.proc = self.handle = self.port = None
        self.closed = False
        self.motion = None
        self.pet = None
        self.through = False
        self.visible = False
        self.commands = Queue()

    def _receive(self, timeout):
        result = self.queue.get(timeout=timeout)
        if not isinstance(result, dict):
            raise OSError("stage exited")
        return result

    def _open(self):
        global STAGE_PORT
        if self.proc and self.proc.poll() is None:
            return
        self._release()
        self.proc, self.handle = companion_host.start()
        self.queue = Queue()
        Thread(target=_reader, args=(self.proc, self.queue), daemon=True).start()
        self.port = STAGE_PORT = self._receive(18)["port"]

    def _release(self):
        global STAGE_PORT
        if self.port:
            self.commands.put(("pet", self.port, False))
        if self.port == STAGE_PORT:
            STAGE_PORT = None
        proc, handle = self.proc, self.handle
        self.proc = self.handle = self.port = None
        if proc:
            try:
                proc.stdin.close()
                proc.wait(timeout=6)
            except (OSError, TimeoutError, companion_host.subprocess.TimeoutExpired):
                if proc.poll() is None:
                    proc.kill()
                    proc.wait()
            finally:
                if handle:
                    ctypes.windll.kernel32.CloseHandle(handle)
                proc.stdout.close()

    def send(self, action, **data):
        with self.lock:
            if self.closed:
                return dict(ok=False, error="工作台正在退出")
            try:
                if action == "open":
                    self._open()
                if not self.proc:
                    return dict(ok=False, error="请先打开交互页")
                packet = json.dumps(dict(action=action, **data), allow_nan=False)
                self.proc.stdin.write((packet + "\n").encode("ascii"))
                self.proc.stdin.flush()
                return dict(self._receive(5), pet=self.visible, through=self.through)
            except ValueError as error:
                self._release()
                return dict(ok=False, error=str(error))
            except (Empty, OSError, KeyError):
                self._release()
                return dict(ok=False, error="鲸语连接中断，请检查本机模型和 Python 环境后重试")

    def request(self, payload):
        action = payload.get("action", "open")
        if action == "auto" and self.motion and self.port and type(payload.get("enabled")) is bool:
            self.motion.enable(payload["enabled"])
            action = "status"
        if action in ("open", "status", "stop"):
            result = self.send(action)
            if self.motion and result["ok"]:
                result.update(auto=self.motion.enabled, mood=self.motion.label, source=self.motion.source)
            return result
        if action == "pet" and type(payload.get("enabled")) is bool:
            if not self.port or self.closed:
                return dict(ok=False, error="舞台尚未启动")
            self.commands.put(("pet", self.port, payload["enabled"]))
            return dict(ok=True, pet=payload["enabled"], ready=True, through=False)
        return dict(ok=False, error="无效的交互操作")

    def suspend(self):
        if self.motion and self.motion.enabled:
            self.motion.enable(False)
        with self.lock:
            self._release()

    def close(self):
        if self.motion:
            self.motion.close()
        with self.lock:
            self.closed = True
            self._release()
