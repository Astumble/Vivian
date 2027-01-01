"""Native web tools. No public network or user credentials in tests."""
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread

from uuid import uuid4
import desktop
from vivian_agent.bootstrap.workspace import close_workbench
from vivian_agent.workbench.api import WorkbenchService
from test_commands_runtime import _Completion, _ModelServer
from vivian_agent.extensions.agents import engine, review

URL = "https://example.invalid/vivian-test"
SEARCH = ("web_search", {"queries": ["synthetic-paper-bridge"]})
FETCH = ("web_fetch", {"url": URL})


def execute(tmp_path, monkeypatch, calls, decision):
    for name in ("LOCALAPPDATA", "APPDATA", "USERPROFILE", "VIVIAN_HOME", "TEMP", "TMP"):
        (tmp_path/name).mkdir()
        monkeypatch.setenv(name, str(tmp_path/name))
    monkeypatch.setattr(review, "_settings_file", None)
    monkeypatch.setenv("VIVIAN_API_KEY", "local-fixture")
    root = tmp_path/"project"
    root.mkdir()
    # Also block remote sockets in the Node child, even if a provider ignores the fixture.
    guard = tmp_path/"local-only.cjs"
    guard.write_text("""const proto = require('node:net').Socket.prototype;
const connect = proto.connect;
proto.connect = function(...args) {
  const dest = Array.isArray(args[0]) ? args[0][0] : args[0];
  const host = typeof dest === 'object' ? dest.host : args[1];
  if (!['127.0.0.1', 'localhost', '::1'].includes(host)) throw Error('Loopback only');
  return connect.apply(this, args);
};""", encoding="utf8")
    launch = engine.runtime
    def restricted(*args, **kwargs):
        client = launch(*args, **kwargs)
        client.config.env["NODE_OPTIONS"] = '--require="' + guard.as_posix() + '"'
        return client
    monkeypatch.setattr(engine, "runtime", restricted)
    approvals, outcomes = [], []
    script = [_Completion("", tool_call=call) for call in calls]+[_Completion("ok")]
    with _ModelServer(script) as stub:
        monkeypatch.setenv("VIVIAN_BASE_URL", stub.url)
        wb = WorkbenchService(root, memory_registry=desktop.registry(offline_test=True))
        try:
            note = wb.create_note(dict(kind="chat", title="合成验证"))["note"]["meta"]["id"]
            turn = wb.turns.start(dict(agent="vivian", note_id=note, prompt="查找公开资料",
                                   confirm=True, idempotency_key=str(uuid4())))["turn_id"]
            rt = wb.turns.active(turn)
            for event in rt.stream(turn):
                if event["type"] == "ApprovalRequested":
                    info = event["data"]
                    approvals.append(info["name"])
                    choice = "allow" if decision(len(approvals)) else "deny"
                    rt.approve(turn, info["tool_call_id"], choice)
                if event["type"] == "ToolResult":
                    data = event["data"]
                    outcomes.append((data["name"], data["allowed"], data["ok"]))
            assert wb.turns.snapshot(turn)["status"] == "completed"
            packets = stub.captured()
        finally:
            close_workbench(wb)
    tools = {x["name"] for x in packets[0]["tools"]}
    assert {"web_fetch", "web_search"} <= tools
    assert approvals == [name for name, _ in calls]
    assert outcomes == [(name, decision(i), decision(i)) for i,name in enumerate(approvals,1)]
    assert len(packets) == len(script)
    return [json.dumps(p["messages"][-1], ensure_ascii=False) for p in packets[1:]]


def test_real_profile_offers_both_tools_and_denies_without_approval(tmp_path, monkeypatch):
    execute(tmp_path, monkeypatch, [SEARCH,FETCH], lambda _: False)


def test_approved_web_calls_return_sources_and_page_once(tmp_path, monkeypatch):
    # Only the two provider endpoints are substituted. Keep the actual tool registry,
    # approval bridge, SDK loop and response decoders.
    requests = []
    class LocalWeb(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            requests.append((self.path, body.get("query", body.get("url"))))
            result = {"/search": {"results":[{"url":URL, "title":"BRIDGE-793",
                       "snippet":"ARCH-907", "date":None}]},
                      "/fetch": {"content":"BRIDGE-PAGE-306"}}[self.path]
            payload = json.dumps(result).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

    with ThreadingHTTPServer(("127.0.0.1",0), LocalWeb) as web:
        addr = "http://127.0.0.1:"+str(web.server_port)
        patch = tmp_path/"loopback.patch.yml"
        patch.write_text(f"""- id: web
  config:
    searchProvider: deepseek-search-api
    fetchProvider: deepseek-fetch-api
- id: web-deepseek-api
  config:
    searchBaseURL: {addr}
    fetchBaseURL: {addr}
""",encoding="utf8")
        original = engine.runtime
        def local(*args, **kwargs):
            client = original(*args, **kwargs)
            client.config.patches += (str(patch),)
            return client
        monkeypatch.setattr(engine, "runtime", local)
        worker = Thread(target=web.serve_forever, daemon=True)
        worker.start()
        try:
            result = execute(tmp_path, monkeypatch, [SEARCH,FETCH,SEARCH,FETCH], lambda n:n<=2)
        finally:
            web.shutdown()
            worker.join()
    assert requests == [("/search", SEARCH[1]["queries"][0]), ("/fetch",URL)]
    assert "BRIDGE-793" in result[0] and URL in result[0]
    assert "BRIDGE-PAGE-306" in result[1]
    assert "BRIDGE-793" not in result[2] and "BRIDGE-PAGE-306" not in result[3]
