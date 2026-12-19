"""Ephemeral Minimal settings. No files, inherited environment or credential reads."""
import json
import re
from http.client import HTTPSConnection, HTTPException
from threading import Lock
from urllib.parse import urlsplit


PRESETS = {
    "deepseek": ("DeepSeek", "https://api.deepseek.com", "deepseek-flash"),
    "openai": ("OpenAI", "https://api.openai.com/v1", "gpt-4o-mini"),
    "qwen": ("阿里云百炼 · 北京", "https://dashscope.aliyuncs.com/compatible-mode/v1", "qwen-plus"),
    "siliconflow": ("硅基流动", "https://api.siliconflow.cn/v1", "Qwen/Qwen3-8B"),
    "groq": ("Groq", "https://api.groq.com/openai/v1", "llama-3.3-70b-versatile"),
}
MODEL = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9._:/-]{0,159}")


def probe(endpoint, secret, model):
    """A single HTTPS request. Never follow redirects or relay remote error bodies."""
    url = urlsplit(endpoint)
    conn = HTTPSConnection(url.hostname, timeout=10)
    try:
        conn.request("GET", url.path + "/models", headers={"Authorization": "Bearer " + secret})
        response = conn.getresponse()
        if response.status != 200:
            hint = {401: "密钥无效或已过期", 403: "访问受限，请检查权限和区域",
                    404: "此接口未提供模型列表", 429: "请求受限或额度不足"}
            return dict(ok=False, error=f"HTTP {response.status} · " + hint.get(response.status, "模型列表请求失败"))
        payload = json.loads(response.read(2_000_000))
        rows = payload.get("data") if isinstance(payload, dict) else None
        if not isinstance(rows, list):
            return dict(ok=False, error="服务未返回有效的模型列表")
        models = sorted({row["id"] for row in rows if isinstance(row, dict)
                         and isinstance(row.get("id"), str) and MODEL.fullmatch(row["id"])
                         and secret not in row["id"]})
        return dict(ok=True, models=models, available=model in models)
    except (ValueError, OSError, HTTPException, RecursionError):
        return dict(ok=False, error="无法读取模型列表，请检查网络、TLS 证书或稍后重试。")
    finally:
        conn.close()


class SessionProviders:
    def __init__(self):
        self.lock = Lock()
        self._entries = {}
        self._active = ""

    def worker_config(self):
        with self.lock:
            if not self._active:
                return None
            model, secret = self._entries[self._active]
            name, endpoint, _ = PRESETS[self._active]
            return dict(name=name, endpoint=endpoint, model=model, secret=secret)

    def _summary(self):
        items = [dict(id=key, name=name, endpoint=endpoint, saved=key in self._entries,
                      model=self._entries[key][0] if key in self._entries else default)
                 for key, (name, endpoint, default) in PRESETS.items()]
        return dict(ok=True, active=self._active, items=items)

    def request(self, data):
        action, key = data.get("action"), data.get("id")
        with self.lock:
            if action == "list":
                return self._summary()
            if not isinstance(key, str) or key not in PRESETS:
                return dict(ok=False, error="请选择支持的服务商")
            if action == "clear":
                self._entries.pop(key, None)
                if self._active == key:
                    self._active = ""
                return self._summary()
            model, secret = data.get("model"), data.get("secret", "")
            if secret == "" and key in self._entries:
                secret = self._entries[key][1]
            if not isinstance(secret, str) or not re.fullmatch(r"[!-~]{8,2048}", secret):
                return dict(ok=False, error="请输入有效的 API Key，不能包含空格或换行")
            if not isinstance(model, str) or not MODEL.fullmatch(model) or secret in model:
                return dict(ok=False, error="请检查模型 ID")
            if action == "save":
                self._entries[key] = (model, secret)
                self._active = key
                return self._summary()
            if action != "test":
                return dict(ok=False, error="未知操作")
        return probe(PRESETS[key][1], secret, model)
