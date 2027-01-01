"""Only reviewed exact matches can be retrieved from the durable speech library."""

import json
from threading import RLock
from urllib.parse import urlsplit
from uuid import uuid4
import http.client

from native_app.live2d.profile import read, save, within, slug
from vivian_agent.application.memory_policy import classify
from .quality import DEFAULTS, canonical, inspect_voice
from .studio import fingerprint


def scope(settings, style):
    return json.dumps(
        [settings[k] for k in ("profile", "binding", "version", "key")] + ["zh", style],
        ensure_ascii=False,
        separators=(",", ":"),
    )


class Library:
    def __init__(self, root):
        self.root = root
        self.path = within(root, "library.json")
        self.rows = read(self.path) if self.path.exists() else {}
        self.limits = DEFAULTS.copy()
        self.lock = RLock()

    def _eligible(self, row):
        q = row["quality"]
        return (
            row["approved"]
            and q["status"] == "pass"
            and q.get("content") == 1
            and q.get("limits") == self.limits
            and q.get("speaker", {}).get("status") == "pass"
            and q.get("noise_check", {}).get("status") == "pass"
        )

    def _direct(self, row, key, style):
        q = row["quality"]
        return (
            row["scope"] == key
            and row["style"] == style
            and row["source"] == "local"
            and self._eligible(row)
            and not q["speaker"].get("anchors")
            and 2.0 <= q["duration"] <= 12.0
        )

    def _anchors(self, key, text, style):
        found, seen, values = [], {canonical(text)}, set()
        with self.lock:
            # Prefer the two longest general-purpose examples, never a short clip
            # whose own admission used secondary references.
            choices = sorted(
                (row for row in self.rows.values() if self._direct(row, key, style)),
                key=lambda row: row["quality"]["duration"],
                reverse=True,
            )
            for row in choices:
                label = canonical(row["text"])
                if label in seen or row["digest"] in values:
                    continue
                try:
                    path = self.resolve(row["id"])
                except (ValueError, OSError):
                    continue
                seen.add(label)
                values.add(row["digest"])
                found.append((row["id"], path))
                if len(found) == 2:
                    return found
        return []

    def _check_dependencies(self, row):
        votes = row["quality"].get("speaker", {}).get("anchors")
        if votes is None:
            return
        if len(votes) != 2:
            raise ValueError("短句音色证据不完整")
        for item in votes:
            other = self.rows.get(item)
            if not other or not self._direct(other, row["scope"], row["style"]):
                raise ValueError("辅助音色证据已失效")
            self.resolve(item)

    def check(self, key, text, style, path, recognized, reference, *, local=True):
        anchors = (lambda: self._anchors(key, text, style)) if local else None
        return inspect_voice(path, text, recognized, reference, self.limits, anchors=anchors)

    def screen(
        self, key, text, style, path, recognized, reference, *, source="local", stop=lambda: False
    ):
        quality = self.check(key, text, style, path, recognized, reference, local=source == "local")
        row = dict(
            id=uuid4().hex,
            scope=key,
            text=text,
            style=style,
            source=source,
            file=str(path.relative_to(self.root)),
            digest=fingerprint(path),
            quality=quality,
            approved=False,
        )
        if stop():
            raise InterruptedError()
        with self.lock:
            if len(self.rows) >= 1000:
                raise ValueError("语音记录已达 1000 条，请切换档案库或整理")
            self.rows[row["id"]] = row
            save(self.path, self.rows)
        return row

    def resolve(self, item):
        row = self.rows[slug(item)]
        path = within(self.root, row["file"])
        if fingerprint(path) != row["digest"]:
            raise ValueError("音频发生变化，需重新生成")
        return path

    def approve(self, item, confirm):
        with self.lock:
            row = self.rows[item]
            q = row["quality"]
            if (
                confirm is not True
                or q.get("status") != "pass"
                or q.get("limits") != self.limits
                or (
                    q.get("speaker", {}).get("status") != "pass"
                    or q.get("noise_check", {}).get("status") != "pass"
                    or q.get("content") != 1
                )
            ):
                raise ValueError("须通过全部质检并人工确认，阈值改变后请重新质检")
            self._check_dependencies(row)
            self.resolve(item)
            row["approved"] = True
            save(self.path, self.rows)

    def phrases(self, key, text, style):
        """Segmentation hints only. match() must still validate every audio file."""
        with self.lock:
            return {
                row["text"]
                for row in self.rows.values()
                if row["scope"] == key
                and row["style"] == style
                and row["text"] in text
                and self._eligible(row)
            }

    def match(self, key, text, style):
        with self.lock:
            for item, row in reversed(self.rows.items()):
                if (
                    row["scope"] == key
                    and row["text"] == text
                    and row["style"] == style
                    and self._eligible(row)
                ):
                    try:
                        self._check_dependencies(row)
                        return self.resolve(item)
                    except (ValueError, OSError):
                        continue

    def recent(self, profile):
        with self.lock:
            return [
                {k: v for k, v in row.items() if k not in ("digest", "file")}
                for row in list(self.rows.values())[::-1]
                if json.loads(row["scope"])[0] == profile
            ][:24]


class Cloud:
    """Text-only, individually consented synthesis. URL and secret are host-owned."""

    def __init__(self, url, voice, key, *, token="", test=False):
        self.endpoint = urlsplit(url)
        self.voice, self.key, self.token = voice, key, token
        host = self.endpoint.hostname
        local = host == "127.0.0.1" and test and self.endpoint.scheme == "http"
        if (
            not host
            or self.endpoint.username
            or self.endpoint.password
            or self.endpoint.query
            or self.endpoint.fragment
            or not voice
            or not key
            or (not local and self.endpoint.scheme != "https")
        ):
            raise ValueError("需要预先设置 HTTPS 语音端点和同音色标识")
        self.connection = http.client.HTTPConnection if local else http.client.HTTPSConnection

    def synthesize(self, key, text, dest, consent):
        if key != self.key or consent is not True or classify(text) > 1 or len(text) > 72:
            raise PermissionError("该语句未授权、音色不匹配或包含私人信息")
        connection = self.connection(self.endpoint.hostname, self.endpoint.port, timeout=12)
        try:
            headers = {"Content-Type": "application/json"}
            if self.token:
                headers["Authorization"] = "Bearer " + self.token
            connection.request(
                "POST",
                self.endpoint.path or "/",
                json.dumps(dict(text=text, voice=self.voice, format="wav")),
                headers,
            )
            response = connection.getresponse()
            if response.status != 200 or response.headers.get_content_type() != "audio/wav":
                raise ValueError("云服务未返回 WAV")
            body = response.read(8 * 1024**2 + 1)
            if len(body) > 8 * 1024**2 or not body.startswith(b"RIFF"):
                raise ValueError("云语音文件无效")
            dest.write_bytes(body)
        finally:
            connection.close()
