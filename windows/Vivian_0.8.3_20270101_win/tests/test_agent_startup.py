"""Cold / subsequent SDK process checks. Only synthetic data and a loopback provider."""
from contextlib import nullcontext
from http.client import HTTPConnection
import json
from time import perf_counter
from types import SimpleNamespace
from urllib.parse import urlsplit
from uuid import uuid4
from weakref import ref

from deepseek_harness import HarnessClient
from test_commands_runtime import _Completion, _ModelServer
from vivian_agent.extensions.agents import engine, review, stage_tool
from vivian_agent.extensions.agents.tool_bridge import ToolBridge


def job_for(decision, calls):
    def handle(op, args):
        calls.append((op, args))
        return dict(ok=True, count=0)

    return SimpleNamespace(state={"turn_id": uuid4().hex}, conversation=handle,
                           interruptible=lambda _: nullcontext(), ask=lambda *_: decision,
                           audit=lambda *a, **kw: None, emit=lambda *a, **kw: None)


def request_grant(bridge, call):
    return bridge.ask(dict(sessionId=bridge.job.state["turn_id"], toolName="conversation",
                           callId=call, reason=json.dumps(dict(tool="conversation",
                           args=dict(op="history", args=dict(limit=1))))))


def test_listener_runs_only_in_a_turn_with_an_approved_local_tool(tmp_path, monkeypatch):
    activated = []
    original = stage_tool.ThreadingHTTPServer.server_activate

    def listen(server):
        activated.append(server)
        original(server)

    monkeypatch.setattr(stage_tool.ThreadingHTTPServer, "server_activate", listen)
    calls = []
    bridge = ToolBridge(job_for(False, calls), tmp_path, lambda: None, ("", 0, 0, "safe"))
    with stage_tool.transport(bridge) as config:
        issuer = ref(bridge.issue_grant)
        assert not activated
        assert not request_grant(bridge, "declined")
        assert not activated
        bridge.job.ask = lambda *_: True
        assert request_grant(bridge, "one")
        assert len(activated) == 1
        assert not request_grant(bridge, "one")
        assert request_grant(bridge, "second")
        assert len(activated) == 1
        address = urlsplit(config["VIVIAN_STAGE_ENDPOINT"])
        assert address.hostname == "127.0.0.1"
        for call, expected in (("one", 200), ("one", 403), ("declined", 403)):
            client = HTTPConnection(address.hostname, address.port, timeout=3)
            try:
                client.request("POST", address.path, json.dumps(dict(call=call)), headers={
                    "Authorization": "Bearer " + config["VIVIAN_STAGE_GRANT"]})
                result = client.getresponse()
                assert result.status == expected
                result.read()
            finally:
                client.close()
    assert len(calls) == 1 and calls[0] == ("history", {"limit": 1})
    assert not bridge.grants and activated[0].fileno() == -1
    assert issuer() is None  # Don't retain a closed turn by a self-referential callback.
    assert not request_grant(bridge, "after-close")
    assert not bridge.grants


def test_late_approval_cannot_reopen_a_closed_turn(tmp_path, monkeypatch):
    from threading import Event, Thread

    waiting, resume = Event(), Event()
    answered, calls = [], []
    bridge = ToolBridge(job_for(False, calls), tmp_path, lambda: None, ("", 0, 0, "safe"))

    def paused(*_):
        waiting.set()
        return resume.wait(3)

    def unexpected(*_):
        calls.append(True)
        raise AssertionError("unexpected listener")

    monkeypatch.setattr(stage_tool.ThreadingHTTPServer, "server_activate", unexpected)
    bridge.job.ask = paused
    with stage_tool.transport(bridge):
        worker = Thread(target=lambda: answered.append(request_grant(bridge, "cancelled")))
        worker.start()
        assert waiting.wait(2)
    resume.set()
    worker.join(2)
    assert not worker.is_alive() and answered == [False] and not calls and not bridge.grants


def test_real_sdk_each_turn_has_its_own_process_and_explicit_permissions(tmp_path, monkeypatch):
    for key in ("LOCALAPPDATA", "APPDATA", "USERPROFILE", "VIVIAN_HOME", "TEMP", "TMP"):
        (tmp_path/key).mkdir()
        monkeypatch.setenv(key, str(tmp_path/key))
    profile = tmp_path/"USERPROFILE"
    monkeypatch.setenv("HOME", str(profile))
    monkeypatch.setenv("HOMEDRIVE", profile.drive)
    monkeypatch.setenv("HOMEPATH", str(profile)[2:])
    monkeypatch.setattr(review, "_settings_file", None)
    monkeypatch.setenv("VIVIAN_MODEL", "deepseek-flash")
    workspace = tmp_path/"project"
    workspace.mkdir()
    procs, grants, calls, identities = [], set(), [], set()
    activations = []
    start = HarnessClient.start
    initialize = HarnessClient.initialize
    close = HarnessClient.close
    activate = stage_tool.ThreadingHTTPServer.server_activate

    def listening(server):
        if server.RequestHandlerClass is stage_tool.Receiver:
            activations.append(True)
        activate(server)

    def launch(client):
        env = client.config.env
        assert env["DEEPSEEK_BASE_URL"] == provider.url and provider.url.startswith("http://127.0.0.1:")
        assert env["DEEPSEEK_API_KEY"] == synthetic_key
        assert env["VIVIAN_STAGE_GRANT"] not in grants
        grants.add(env["VIVIAN_STAGE_GRANT"])
        assert env["VIVIAN_SHELL"] == "0" and env["DSH_PERMISSION_MODE"] == "workspace-write"
        marks["start"] = perf_counter()
        start(client)
        procs.append(client._proc)
        marks["spawn"] = perf_counter()

    def handshake(client, **kwargs):
        assert kwargs["approval_requests"] is True
        answer = initialize(client, **kwargs)
        marks["initialized"] = perf_counter()
        return answer

    def stop(client):
        close(client)
        marks["closed"] = perf_counter()

    monkeypatch.setattr(stage_tool.ThreadingHTTPServer, "server_activate", listening)
    monkeypatch.setattr(HarnessClient, "start", launch)
    monkeypatch.setattr(HarnessClient, "initialize", handshake)
    monkeypatch.setattr(HarnessClient, "close", stop)
    prompts = [uuid4().hex for _ in range(4)]
    tool = ("conversation", dict(op="history", args=dict(limit=1)))
    script = [_Completion("local"), _Completion("local"),
              _Completion("", tool_call=tool), _Completion("local"),
              _Completion("", tool_call=tool), _Completion("local")]
    with _ModelServer(script) as provider:
        monkeypatch.setenv("VIVIAN_BASE_URL", provider.url)
        for i, prompt in enumerate(prompts):
            synthetic_key = "offline-" + uuid4().hex
            monkeypatch.setenv("VIVIAN_API_KEY", synthetic_key)
            job = job_for(i == 2, calls)
            identities.add(job.state["turn_id"])
            marks = {}
            response = script[len(provider.captured())]
            entered = response.entered.set

            def arrival():
                marks["request"] = perf_counter()
                entered()

            monkeypatch.setattr(response.entered, "set", arrival)
            result = engine.execute(job, workspace, tmp_path/"runtime", prompt, lambda: None,
                                    ("synthetic", 0, 0, "safe"))
            marks["returned"] = perf_counter()
            assert result == "local" and procs[-1].poll() is not None
            assert len(activations) == int(i >= 2)
            assert len(calls) == int(i >= 2)
            body = json.dumps(provider.captured()[-1])
            assert prompt in body and not any(old in body for old in prompts[:i])
            assert not any(secret in body for secret in grants)
            print("sdk round", i+1, "ms", {k:round(1000*(v-marks["start"]), 1) for k, v in marks.items()})
        assert len(provider.captured()) == 6
    assert len({p.pid for p in procs}) == len(grants) == len(identities) == 4
