import json
from uuid import uuid4
import pytest
from test_commands_runtime import _ModelServer, _Completion
from test_workbench import configure, run_turn
from native_app.clients import install
from native_app.commercial import _desktop_handler
from vivian_agent.service import LocalService


@pytest.mark.parametrize("decision", ["allow", "deny", "cancel"])
def test_live2d_native_tool(tmp_path, monkeypatch, decision):
    calls = [
        _Completion("", tool_call=("live2d", {"op": "character.create", "args": {"character": "coral"}})),
        _Completion("处理结束", allow_disconnect=True),
    ]
    with _ModelServer(calls) as model:
        configure(monkeypatch, tmp_path, model)
        service = LocalService(tmp_path / "workspace", host_url="http://127.0.0.1:1")
        wb = service.workbench
        install(wb)
        service.dispatcher = None
        host = _desktop_handler(service, "local-test")
        try:
            if decision == "cancel":
                note = wb.create_note({"title": "取消"})["note"]["meta"]["id"]
                row = wb.turns.start(
                    dict(
                        agent="vivian",
                        note_id=note,
                        prompt="创建本地测试角色",
                        confirm=True,
                        idempotency_key=uuid4().hex,
                    )
                )
                key = row["turn_id"]
                runtime = wb.turns.active(key)
                for event in runtime.stream(key):
                    if event["type"] == "ApprovalRequested":
                        runtime.cancel(key)
                assert wb.turns.snapshot(key)["status"] == "cancelled"
            else:
                state, events = run_turn(wb, "创建本地测试角色", decision)
                assert state["status"] == "completed"
                assert "live2d" in [t["name"] for t in model.captured()[0]["tools"]]
                (result,) = [e["data"] for e in events if e["type"] == "ToolResult"]
                assert result["ok"] == (decision == "allow")
                if decision == "allow":
                    assert "fullbody" in json.dumps(model.captured()[1]["messages"])
            assert ("coral" in host.companion.call("character.list")["characters"]) == (decision == "allow")
        finally:
            host.companion.close()


def test_workflow_uses_same_approval_and_stage(tmp_path, monkeypatch):
    import time

    calls = [
        _Completion("", tool_call=("live2d", {"op": "model.inspect", "args": {}})),
        _Completion("检查完成"),
    ]
    with _ModelServer(calls) as model:
        configure(monkeypatch, tmp_path, model)
        service = LocalService(tmp_path / "workspace", host_url="http://127.0.0.1:1")
        service.dispatcher = None
        wb = service.workbench
        install(wb)
        host = _desktop_handler(service, "test")
        try:
            key = wb.create_note({"title": "检查角色"})["note"]["meta"]["id"]
            plan = dict(
                entry=key,
                limit=4,
                steps={key: dict(agent="vivian", review=True, next="", match="", contains="")},
            )
            command = wb.turns.orchestration.command
            row = command(dict(action="start", plan=plan, confirm=True, request=uuid4().hex))["run"]
            approvals = []
            start = time.monotonic()
            while row["active"] and time.monotonic() - start < 60:
                if row["pending"]:
                    approvals.append(row["pending"]["kind"])
                    command(dict(action="decide", id=row["id"], token=row["pending"]["token"], allow=True))
                time.sleep(0.1)
                row = command(dict(action="status"))["run"]
            assert approvals == ["step", "tool"], row
            assert row["output"] == "检查完成"
            assert "509" in json.dumps(model.captured()[1]["messages"])
        finally:
            wb.turns.orchestration.shutdown()
            host.companion.close()


def test_cancel_after_authorized_speech_clears_timeline(tmp_path, monkeypatch):
    delayed = _Completion("结束", blocked=True, allow_disconnect=True)
    calls = [
        _Completion(
            "", tool_call=("live2d", {"op": "speech.sync", "args": {"duration": 50, "envelope": [0, 0.7, 0]}})
        ),
        delayed,
    ]
    with _ModelServer(calls) as model:
        configure(monkeypatch, tmp_path, model)
        service = LocalService(tmp_path / "workspace", host_url="http://127.0.0.1:1")
        service.dispatcher = None
        wb = service.workbench
        install(wb)
        host = _desktop_handler(service, "test")
        room = host.companion
        try:
            room.call("runtime.start")
            note = wb.create_note({"title": "停止口型"})["note"]["meta"]["id"]
            row = wb.turns.start(
                dict(agent="vivian", note_id=note, prompt="口型", confirm=True, idempotency_key=uuid4().hex)
            )
            key = row["turn_id"]
            runtime = wb.turns.active(key)
            handled = False
            for event in runtime.stream(key):
                if event["type"] == "ApprovalRequested":
                    runtime.approve(key, event["data"]["tool_call_id"], "allow")
                if event["type"] == "ToolResult":
                    assert event["data"]["ok"]
                    assert room.call("state.get")["active"]
                    handled = True
                    runtime.cancel(key)
                    delayed.release.set()
            assert handled and wb.turns.snapshot(key)["status"] == "cancelled"
            assert not room.call("state.get")["active"]
        finally:
            delayed.release.set()
            room.close()
