"""单次 Chat Completions SSE 请求。只消费原生文本增量，无自动重试或重定向。"""
import hashlib
import json
import re
import socket
import threading
from collections.abc import Iterator
from dataclasses import dataclass
from http.client import HTTPSConnection
from urllib.parse import urlsplit

from vivian_agent.ports.secrets import SecretStore


@dataclass(frozen=True)
class Profile:
    name: str
    endpoint: str
    model: str

    def __post_init__(self):
        if not re.fullmatch(r"[a-z][a-z0-9_-]{0,31}", self.name):
            raise ValueError("invalid profile name")
        if not re.fullmatch(r"[A-Za-z0-9._:/-]{1,128}", self.model):
            raise ValueError("invalid model")
        if not re.fullmatch(r"https://[A-Za-z0-9.-]+(:[0-9]{1,5})?(/[a-zA-Z0-9_.-]+)*/chat/completions", self.endpoint):
            raise ValueError("expected HTTPS chat completions URL")
        url = urlsplit(self.endpoint)
        if not url.hostname or url.port == 0 or ".." in self.endpoint:
            raise ValueError("invalid endpoint")

    @property
    def credential(self) -> str:
        # 更改任何一项都不能沿用之前授权给另一个服务的密钥。
        identity = json.dumps([self.name, self.endpoint, self.model]).encode()
        return "stream-" + hashlib.sha256(identity).hexdigest()


def deltas(response) -> Iterator[str]:
    """读取分段的 UTF-8 SSE，未收到完成标志的连接按异常处理。"""
    total = 0
    fields: list[str] = []
    while True:
        raw = response.readline(65537)
        total += len(raw)
        if not raw or len(raw) > 65536 or total > 16 * 1024 * 1024:
            raise ValueError("invalid or incomplete stream")
        line = raw.decode("utf8").rstrip("\r\n")
        if line.startswith("data:"):
            fields.append(line[5:].lstrip(" "))
        if line or not fields:
            continue
        data = "\n".join(fields)
        fields.clear()
        if data == "[DONE]":
            return
        item = json.loads(data)
        if not isinstance(item, dict) or "error" in item or not isinstance(item.get("choices"), list):
            raise ValueError("invalid event")
        if not item["choices"]:
            continue
        delta = item["choices"][0]["delta"]
        if delta.get("tool_calls") or delta.get("function_call"):
            raise ValueError("tool execution not enabled")
        text = delta.get("content")
        if text is not None and not isinstance(text, str):
            raise ValueError("expected text")
        if text:
            yield text


class ChatProvider:
    """每个任务使用独立连接。取消时主动中断已建立的套接字。"""

    def __init__(self, profile: Profile, secrets: SecretStore, connect=HTTPSConnection):
        self.profile, self.secrets, self.connect = profile, secrets, connect
        self.stopped = threading.Event()
        self.sock: socket.socket | None = None

    def cancel(self):
        self.stopped.set()
        sock = self.sock
        if sock is not None:
            try:
                sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass

    def chat(self, text: str) -> str:
        return "".join(self.stream(text))

    def stream(self, text: str) -> Iterator[str]:
        key = self.secrets.get(self.profile.credential)
        if not key or not re.fullmatch(r"[!-~]+", key) or self.stopped.is_set():
            raise ValueError("provider unavailable")
        url = urlsplit(self.profile.endpoint)
        body = json.dumps(dict(model=self.profile.model, stream=True,
                               messages=[{"role": "user", "content": text}])).encode()
        connection = self.connect(url.hostname, url.port or 443, timeout=20)
        try:
            connection.connect()
            self.sock = connection.sock
            if self.stopped.is_set():
                return
            connection.request("POST", url.path, body=body, headers={
                "Authorization": "Bearer " + key, "Content-Type": "application/json", "Accept": "text/event-stream"})
            with connection.getresponse() as response:
                if response.status != 200 or response.headers.get_content_type() != "text/event-stream":
                    raise ValueError("stream unavailable")
                for part in deltas(response):
                    if self.stopped.is_set():
                        return
                    yield part
        finally:
            self.sock = None
            connection.close()
