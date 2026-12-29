from uuid import uuid4
import pytest
import time
import json
from test_commands_runtime import _ModelServer, _Completion
from test_workbench import configure, run_turn
from native_app.clients import install
from native_app.commercial import _desktop_handler
from vivian_agent.service import LocalService


def host_at(tmp_path):
    service = LocalService(tmp_path / "workspace", host_url="http://127.0.0.1:1")
    install(service.workbench)
    service.dispatcher = None
    return _desktop_handler(service, "local-test")


def request(host, op, **args):
    return host.interaction.request(dict(version=1, op=op, args=args))


def test_lifecycle_and_confirmations(tmp_path, monkeypatch):
    monkeypatch.setenv("VIVIAN_HOME", str(tmp_path / "home"))
    host = host_at(tmp_path)
    try:
        assert not request(host, "state.get")["running"]
        assert request(host, "runtime.start")["ok"]
        state = request(host, "state.get")
        assert state["input"]["mode"] == "off" and not state["output"]["speaker"]
        assert not request(host, "listen.start", mode="duplex")["ok"]
        assert not request(host, "voice.import", filename="../no.wav", rights=True)["ok"]
        assert request(host, "dialog.decide", text="为什么")["decision"]["action"] == "deep"
        assert request(host, "runtime.stop")["ok"]
        assert not request(host, "speech.say", text="你好")["ok"]
    finally:
        host.interaction.close()
        host.companion.close()


@pytest.mark.parametrize("decision", ["allow", "deny"])
def test_harness_routes_once(tmp_path, monkeypatch, decision):
    calls = [_Completion("", tool_call=("interaction", {"op": "state.get", "args": {}})), _Completion("收到")]
    with _ModelServer(calls) as model:
        configure(monkeypatch, tmp_path, model)
        host = host_at(tmp_path)
        try:
            request(host, "runtime.start")
            state, events = run_turn(host.service.workbench, "查看本机交互状态", decision)
            assert state["status"] == "completed"
            (tool,) = [e["data"] for e in events if e["type"] == "ToolResult"]
            assert tool["ok"] == (decision == "allow")
            msg = json.dumps(model.captured()[1]["messages"])
            assert ("interaction_version" in msg) == (decision == "allow")
            assert "X-Fusion-Session" not in msg
        finally:
            host.interaction.close()
            host.companion.close()


def test_workflow_and_forbidden_approval(tmp_path, monkeypatch):
    steps = [
        _Completion("", tool_call=("interaction", {"op": "desktop.authorize", "args": {"level": 2}})),
        _Completion("", tool_call=("interaction", {"op": "state.get", "args": {}})),
        _Completion("工作流核对完成"),
    ]
    with _ModelServer(steps) as model:
        configure(monkeypatch, tmp_path, model)
        host = host_at(tmp_path)
        wb = host.service.workbench
        try:
            assert request(host, "runtime.start")["ok"]
            note = wb.create_note({"title": "隔离工作流"})["note"]["meta"]["id"]
            plan = dict(
                entry=note,
                limit=4,
                steps={note: dict(agent="vivian", review=True, next="", match="", contains="")},
            )
            command = wb.turns.orchestration.command
            row = command(dict(action="start", plan=plan, confirm=True, request=uuid4().hex))["run"]
            deadline = time.monotonic() + 60
            approvals = []
            while row["active"] and time.monotonic() < deadline:
                if row["pending"]:
                    approvals.append(row["pending"]["kind"])
                    command(dict(action="decide", id=row["id"], token=row["pending"]["token"], allow=True))
                time.sleep(0.1)
                row = command(dict(action="status"))["run"]
            assert approvals == ["step", "tool", "tool"]
            assert row["output"] == "工作流核对完成"
            assert "interaction_version" in json.dumps(model.captured()[-1]["messages"])
            assert not request(host, "state.get")["desktop"]["grants"]
        finally:
            wb.turns.orchestration.shutdown()
            host.interaction.close()
            host.companion.close()


def test_cancel_approved_tool_turn_and_disable_plugin(tmp_path, monkeypatch):
    delayed = _Completion("不应入库", blocked=True, allow_disconnect=True)
    with _ModelServer(
        [_Completion("", tool_call=("interaction", {"op": "state.get", "args": {}})), delayed]
    ) as model:
        configure(monkeypatch, tmp_path, model)
        host = host_at(tmp_path)
        wb = host.service.workbench
        try:
            assert request(host, "runtime.start")["ok"]
            note = wb.create_note({"title": "取消"})["note"]["meta"]["id"]
            row = wb.turns.start(
                dict(
                    agent="vivian", note_id=note, prompt="测试取消", confirm=True, idempotency_key=uuid4().hex
                )
            )
            key = row["turn_id"]
            rt = wb.turns.active(key)
            for e in rt.stream(key):
                if e["type"] == "ApprovalRequested":
                    rt.approve(key, e["data"]["tool_call_id"], "allow")
                if e["type"] == "ToolResult":
                    assert e["data"]["ok"]
                    rt.cancel(key)
                    delayed.release.set()
            assert wb.turns.snapshot(key)["status"] == "cancelled"
            deadline = time.monotonic() + 1
            while request(host, "state.get")["task"] and time.monotonic() < deadline:
                time.sleep(0.02)
            assert not request(host, "state.get")["task"]
            assert not request(host, "memory.query", query="不应入库")["hits"]
            host.interaction.stop()
            host.plugins.request(dict(action="disable", id="live2d"))
            assert not request(host, "runtime.start")["ok"]
        finally:
            delayed.release.set()
            host.interaction.close()
            host.companion.close()
