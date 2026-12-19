"""
宿主"按会话切模型"测试：generation.bind_session_model + 宿主 HTTP /turn 的模型路由。

所属层：测试（tests_ours）。
说明：
  不构造真实 RavenRuntime（那要 provider 凭据且会联网）：用假 AgentLoop / 假宿主对象
  验证三件事：
    1. bind_session_model 只改指定会话、不动全局默认；
    2. 成功时把 pool.bind 的结果绑到会话上；
    3. **切模型失败时绝不偷偷跑回合**（/turn 返回 409 且 engine 一次都没被调用）。
"""

from __future__ import annotations

import json
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

from vivian_agent.generation import bind_session_model
from vivian_agent.runtime_host import _Handler


class _FakePool:
    """假 ProviderPool：记录 bind 参数；bad/model 抛错模拟"凭据缺失"。"""

    def __init__(self) -> None:
        self.bind_calls: list[tuple[str, str | None]] = []

    def bind(self, model: str, provider: str | None = None) -> dict:
        self.bind_calls.append((model, provider))
        if model == "bad/model":
            raise RuntimeError("no credential for bad")
        return {"binding": model}


class _FakeLoop:
    """假 AgentLoop：只有 session binding 相关的三个成员。"""

    def __init__(self) -> None:
        self.provider_pool = _FakePool()
        self.bindings: dict[str, dict] = {}

    def session_model(self, session_id: str) -> str:
        return str(self.bindings.get(session_id, {}).get("binding") or "default-model")

    def set_session_binding(self, session_id: str, binding: dict) -> None:
        self.bindings[session_id] = binding

    def has_session_binding(self, session_id: str) -> bool:
        return session_id in self.bindings


class _FakeEngine:
    """假服务引擎：只记录回合调用（真引擎会调模型、要凭据）。"""

    def __init__(self) -> None:
        self.turns: list[dict] = []

    def run_turn(self, text: str, *, session_id: str, timeout_s: float) -> dict:
        self.turns.append({"text": text, "session_id": session_id, "timeout_s": timeout_s})
        return {"ok": True, "result": {"text": "stub-answer"}, "session_model": None}


class _FakeHost:
    """假宿主：把 apply/inspect 委托给假 loop，其余走真 _Handler 逻辑。"""

    def __init__(self) -> None:
        self.loop = _FakeLoop()
        self.engine = _FakeEngine()

    def apply_session_model(self, session_id: str, model: str, provider: str = "") -> dict:
        return bind_session_model(self.loop, session_id, model, provider)

    def inspect_session_model(self, session_id: str) -> dict:
        return {"ok": True, "session_id": session_id, "model": self.loop.session_model(session_id)}

    def health(self) -> dict:
        return {"ok": True}


class _FakeHostServer:
    """把 runtime_host._Handler 挂到一个真 HTTP 端口上（假宿主对象注入）。"""

    def __init__(self) -> None:
        self.host = _FakeHost()
        handler = type("BoundHandler", (_Handler,), {"host": self.host})
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        self.thread = threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.server.server_address[1]}"

    def __enter__(self) -> "_FakeHostServer":
        self.thread.start()
        return self

    def __exit__(self, *args) -> None:
        self.server.shutdown()


def _post(url: str, payload: dict) -> tuple[int, dict]:
    """POST JSON，返回 (HTTP 状态码, 解析后的 JSON)；4xx 也把 body 读出来。"""
    request = urllib.request.Request(
        url, data=json.dumps(payload).encode("utf-8"), method="POST", headers={"content-type": "application/json"}
    )
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            return response.status, json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as error:
        return error.code, json.loads(error.read().decode("utf-8"))


def _get(url: str) -> dict:
    with urllib.request.urlopen(url, timeout=10) as response:
        return json.loads(response.read().decode("utf-8"))


def test_bind_session_model_switches_one_session_only() -> None:
    """切 A 会话不影响 B 会话，也不改"全局默认"。"""
    loop = _FakeLoop()
    result = bind_session_model(loop, "note:A", "deepseek/deepseek-pro", "deepseek")
    assert result["ok"] is True
    assert loop.bindings["note:A"] == {"binding": "deepseek/deepseek-pro"}
    assert loop.session_model("note:B") == "default-model"
    assert loop.provider_pool.bind_calls == [("deepseek/deepseek-pro", "deepseek")]


def test_bind_session_model_empty_model_is_skipped() -> None:
    """model 为空 = 跟随宿主默认：不 bind、不改任何会话。"""
    loop = _FakeLoop()
    result = bind_session_model(loop, "note:A", "", "")
    assert result["ok"] is True and result["skipped"] is True
    assert loop.provider_pool.bind_calls == []
    assert loop.bindings == {}


def test_bind_session_model_build_failure_is_reported() -> None:
    """反例：provider 构建失败 → ok:false 且会话保持原样。"""
    loop = _FakeLoop()
    result = bind_session_model(loop, "note:A", "bad/model", "bad")
    assert result["ok"] is False
    assert "构建 provider 失败" in result["error"]
    assert loop.bindings == {}


def test_bind_session_model_without_pool() -> None:
    """反例：旧 runtime 没有 provider_pool → 明确报错（不假装成功）。"""

    class _NoPool:
        """只有 session_model 的假 loop。"""

        def session_model(self, session_id: str) -> str:
            return "x"

    result = bind_session_model(_NoPool(), "note:A", "m")
    assert result["ok"] is False
    assert "provider_pool" in result["error"]


def test_turn_binds_session_model_before_running() -> None:
    """/turn 带 model：先把会话绑过去，再跑回合；响应里回带 session_model。"""
    with _FakeHostServer() as fake:
        status, payload = _post(
            fake.url + "/turn",
            {"text": "hi", "session_id": "note:A", "model": "deepseek/deepseek-pro", "provider": "deepseek"},
        )
        assert status == 200 and payload["ok"] is True
        assert fake.host.loop.bindings["note:A"] == {"binding": "deepseek/deepseek-pro"}
        assert len(fake.host.engine.turns) == 1
        assert fake.host.engine.turns[0]["session_id"] == "note:A"
        assert payload["session_model"]["model"] == "deepseek/deepseek-pro"


def test_turn_without_model_keeps_default_binding() -> None:
    """/turn 不带 model：不碰会话绑定（走宿主默认）。"""
    with _FakeHostServer() as fake:
        status, payload = _post(fake.url + "/turn", {"text": "hi", "session_id": "note:B"})
        assert status == 200 and payload["ok"] is True
        assert fake.host.loop.bindings == {}
        assert payload.get("session_model") is None


def test_turn_model_failure_does_not_run_turn() -> None:
    """反例（关键）：切模型失败时 /turn 必须 409 且**一个回合都不跑**（不能悄悄用旧模型）。"""
    with _FakeHostServer() as fake:
        status, payload = _post(
            fake.url + "/turn",
            {"text": "hi", "session_id": "note:A", "model": "bad/model", "provider": "bad"},
        )
        assert status == 409
        assert payload["ok"] is False
        assert "切模型失败" in payload["error"]
        assert fake.host.engine.turns == []


def test_session_model_endpoints_round_trip() -> None:
    """POST /session-model 切、GET /session-model 读回来（验证不花钱）。"""
    with _FakeHostServer() as fake:
        status, payload = _post(
            fake.url + "/session-model",
            {"session_id": "note:C", "model": "deepseek/deepseek-flash", "provider": "deepseek"},
        )
        assert status == 200 and payload["ok"] is True
        read_back = _get(fake.url + "/session-model?session_id=note:C")
        assert read_back["ok"] is True
        assert read_back["model"] == "deepseek/deepseek-flash"
        # 没切过的会话读的是默认
        other = _get(fake.url + "/session-model?session_id=note:D")
        assert other["model"] == "default-model"
