"""只替换远端模型，使用真正的 Vivian 工作台和本机 SDK 进程。"""
import json
from uuid import uuid4
import pytest

from test_commands_runtime import _ModelServer, _Completion
from vivian_agent.workbench.api import WorkbenchService


def run_turn(wb, prompt, decision="deny"):
    note = wb.create_note({"title": "验证"})["note"]["meta"]["id"]
    result = wb.turns.start(dict(agent="vivian", note_id=note, prompt=prompt,
                                confirm=True, idempotency_key=str(uuid4())))
    key = result["turn_id"]
    runtime = wb.turns.active(key)
    events = []
    for event in runtime.stream(key):
        events.append(event)
        if event["type"] == "ApprovalRequested":
            runtime.approve(key, event["data"]["tool_call_id"], decision)
    return wb.turns.snapshot(key), events


def configure(monkeypatch, root, model):
    monkeypatch.setenv("VIVIAN_HOME", str(root / "data"))
    monkeypatch.setenv("VIVIAN_BASE_URL", model.url)
    monkeypatch.setenv("VIVIAN_API_KEY", "keyless-offline")
    monkeypatch.setenv("VIVIAN_MODEL", "deepseek-v4-flash")
    monkeypatch.setenv("VIVIAN_LEARN", "0")
    # Explicit synthetic cap for one optional review. Loopback is not evidence of zero cost.
    monkeypatch.setenv("VIVIAN_REVIEW_MAX_MICRO", "1")
    for period in ("CALL", "DAY", "MONTH"):
        monkeypatch.setenv(f"VIVIAN_BUDGET_{period}_MICRO", "1")
    monkeypatch.delenv("VIVIAN_SHARED_PROJECTS", raising=False)
    monkeypatch.delenv("VIVIAN_LEARNING_PROJECTS", raising=False)


def test_vivian_dialog(tmp_path, monkeypatch):
    with _ModelServer([_Completion("本地确认")]) as model:
        configure(monkeypatch, tmp_path, model)
        wb = WorkbenchService(tmp_path / "中文 工程")
        state, events = run_turn(wb, "检查当前项目")
        assert state["status"] == "completed"
        assert state["text"] == "本地确认"
        assert events[-1]["type"] == "TurnFinished"
        body, = model.captured()
        system = json.dumps(body["system"], ensure_ascii=False)
        assert "Vivian" in system and "You are DeepSeek Harness" not in system
        tools = {item["name"] for item in body["tools"]}
        assert {"read", "write", "edit", "grep", "glob"} <= tools
        assert not {"pwsh", "bash", "apply_patch"} & tools
        assert "中文 工程" in json.dumps(body, ensure_ascii=False)

@pytest.mark.parametrize("decision", ["deny", "allow"])
def test_file_approval(tmp_path, monkeypatch, decision):
    folder = tmp_path / "second project"
    target = folder / "example.txt"
    calls = [_Completion("", tool_call=("write", {"file_path": "example.txt", "content": "verified"})),
             _Completion("已处理")]
    with _ModelServer(calls) as model:
        configure(monkeypatch, tmp_path, model)
        state, events = run_turn(WorkbenchService(folder), "写样例", decision)
        assert state["status"] == "completed"
        requests = [e["data"] for e in events if e["type"] == "ApprovalRequested"]
        assert len(requests) == 1 and "example.txt" in requests[0]["description"]
        result, = [e["data"] for e in events if e["type"] == "ToolResult"]
        assert result["ok"] == (decision == "allow")
        assert target.exists() == (decision == "allow")
        if target.exists():
            assert target.read_text(encoding="utf8") == "verified"

def test_model_learns_from_earlier_session(tmp_path, monkeypatch):
    from vivian_agent.application.memory import Memory
    from vivian_agent.extensions.agents.vivian import project_id
    project = tmp_path / "sample"
    with _ModelServer([_Completion("旧决定是本地动作服务。")]) as model:
        configure(monkeypatch, tmp_path, model)
        wb = WorkbenchService(project)
        first, _ = run_turn(wb, "鲸语怎么启动？")
        assert first["status"] == "completed"
    key = first["turn_id"]
    report = dict(summary="鲸语需要先启动本地动作", importance=.9, concepts=["表情驱动"],
                  links=[{"id": key, "score": .9}])
    with _ModelServer([_Completion("沿用本地动作服务。"), _Completion(json.dumps(report))]) as model:
        configure(monkeypatch, tmp_path, model)
        monkeypatch.setenv("VIVIAN_LEARN", "1")
        state, _ = run_turn(wb, "鲸语怎么启动？能复用之前的做法吗")
        assert state["status"] == "completed"
        assert state["memory"]["status"] == "learned"
        prompt, review = model.captured()
        assert key in json.dumps(prompt["messages"])
        assert not review.get("tools")
        db = Memory(tmp_path / "data" / "memory.sqlite", project_id(project))
        assert db.inspect(key)["weight"] > 1
        assert db.search("表情驱动")[0]["id"] == state["turn_id"]
        assert db.source(key)["messages"][0]["text"] == "鲸语怎么启动？"


def test_headless_workbench_and_memory(tmp_path):
    import os
    from pathlib import Path
    import subprocess
    import sys

    home = tmp_path / "private"
    root = tmp_path / "中文项目"
    root.mkdir()
    launcher = Path(__file__).resolve().parents[1] / "vivian.py"
    process = subprocess.run([sys.executable, "-I", "-B", "-X", "utf8", str(launcher),
                              "--workspace", str(root)], cwd=tmp_path, timeout=25,
                             env={**os.environ, "VIVIAN_HOME": str(home)}, text=True, encoding="utf8",
                             input='{"op":"catalog"}\n{"op":"search","query":"没有内容"}\n',
                             capture_output=True)
    assert process.returncode == 0, process.stderr
    catalog, results = map(json.loads, process.stdout.splitlines())
    assert catalog["data"]["agent"] == "vivian"
    assert catalog["data"]["workspace"] == str(root)
    assert results == {"ok": True, "data": []}


def test_cancel_approval_does_not_record(tmp_path, monkeypatch):
    from vivian_agent.extensions.agents.vivian import memory_for
    folder = tmp_path / "cancel"
    calls = [_Completion("", tool_call=("write", {"file_path": "no.txt", "content": "no"})),
             _Completion("取消", allow_disconnect=True)]
    with _ModelServer(calls) as model:
        configure(monkeypatch, tmp_path, model)
        wb = WorkbenchService(folder)
        note = wb.create_note({"title": "取消测试"})["note"]["meta"]["id"]
        result = wb.turns.start(dict(agent="vivian", note_id=note, prompt="取消测试",
                                    confirm=True, idempotency_key=str(uuid4())))
        key = result["turn_id"]
        runtime = wb.turns.active(key)
        for event in runtime.stream(key):
            if event["type"] == "ApprovalRequested":
                runtime.cancel(key)
        assert wb.turns.snapshot(key)["status"] == "cancelled"
        assert not (folder / "no.txt").exists()
        with pytest.raises(KeyError):
            memory_for(tmp_path / "data", folder).source(key)


def test_followup_on_same_note_and_malformed_review(tmp_path, monkeypatch):
    from vivian_agent.extensions.agents.vivian import memory_for
    root = tmp_path / "工程"
    with _ModelServer([_Completion("橙子"), _Completion("收到"), _Completion("oops")]) as model:
        configure(monkeypatch, tmp_path, model)
        wb = WorkbenchService(root)
        first, _ = run_turn(wb, "水果的名字")
        monkeypatch.setenv("VIVIAN_LEARN", "1")
        result = wb.turns.start(dict(agent="vivian", note_id=first["note_id"], prompt="继续",
                                    confirm=True, idempotency_key=str(uuid4())))
        key = result["turn_id"]
        list(wb.turns.active(key).stream(key))
        state = wb.turns.snapshot(key)
        assert state["status"] == "completed"
        assert state["memory"]["status"] == "indexed" and "review_error" in state["memory"]
        assert "橙子" in json.dumps(model.captured()[1]["messages"], ensure_ascii=False)
        assert memory_for(tmp_path / "data", root).source(key)["previous"] == first["turn_id"]


def test_workbench_http(tmp_path, monkeypatch):
    from pathlib import Path
    import os
    import subprocess
    import sys
    import httpx
    import time

    launcher = Path(__file__).resolve().parents[1] / "vivian.py"
    root = tmp_path / "ui"
    root.mkdir()
    with _ModelServer([_Completion("通过工作台")]) as model:
        configure(monkeypatch, tmp_path, model)
        process = subprocess.Popen([sys.executable, "-I", "-B", "-X", "utf8", str(launcher),
                                    "--workspace", str(root), "--workbench"], cwd=tmp_path,
                                   env=dict(os.environ), stdout=subprocess.PIPE, text=True, encoding="utf8")
        try:
            url = process.stdout.readline().strip().split()[-1]
            assert url.startswith("http://127.0.0.1:")
            with httpx.Client(base_url=url, trust_env=False) as client:
                assert "Vivian 工作台" in client.get("/").text
                assert "vivian" in {a["id"] for a in client.get("/api/v1/agents").json()["data"]["agents"]}
                reply = client.post("/api/v1/notes", json={"title": "验证", "kind": "chat"}).json()
                assert reply["ok"], reply
                note_id = reply["data"]["note"]["meta"]["id"]
                start = dict(note_id=note_id, prompt="检查中文", agent="vivian", confirm=True,
                             idempotency_key=str(uuid4()))
                turn = client.post("/api/v1/turns", json=start).json()["data"]
                deadline = time.monotonic() + 60
                while turn["status"] in {"created", "running"} and time.monotonic() < deadline:
                    time.sleep(.1)
                    turn = client.get("/api/v1/turns/" + turn["turn_id"]).json()["data"]
                assert turn["text"] == "通过工作台" and turn["status"] == "completed", turn
        finally:
            process.terminate()
            process.wait(10)


def test_read_tool_and_block_outside_project(tmp_path, monkeypatch):
    folder = tmp_path / "限定项目"
    folder.mkdir()
    (folder / "check.md").write_text("LOCAL_PROOF_725", encoding="utf8")
    calls = [_Completion("", tool_call=("read", {"file_path": "check.md"})),
             _Completion("", tool_call=("write", {"file_path": "../invalid.txt", "content": "no"})),
             _Completion("完成")]
    with _ModelServer(calls) as model:
        configure(monkeypatch, tmp_path, model)
        state, events = run_turn(WorkbenchService(folder), "读取项目资料", "allow")
        assert state["status"] == "completed"
        assert "LOCAL_PROOF_725" in json.dumps(model.captured()[1]["messages"])
        assert [e["data"]["name"] for e in events if e["type"] == "ApprovalRequested"] == ["read"]
        assert not (tmp_path / "invalid.txt").exists()


def test_approved_personal_engine_injects_link_but_not_private_history(tmp_path, monkeypatch):
    from vivian_agent.extensions.agents.vivian import memory_for
    root = tmp_path / "personal"
    with _ModelServer([_Completion("ok")]) as model:
        configure(monkeypatch, tmp_path, model)
        wb = WorkbenchService(root)
        memory = memory_for(tmp_path / "data", root)
        memory.record("parent", "声音同步", "驱动程序")
        memory.record("child", "latency", "HISTORY_EVIDENCE", parent="parent")
        memory.record("hidden", "声音同步", "PRIVATE_EVIDENCE", privacy=3)
        report = memory.experiment()
        memory.activate(report["id"], "personal-v1", confirm=True)
        state, _ = run_turn(wb, "声音同步")
        body = json.dumps(model.captured()[0]["messages"])
        assert "HISTORY_EVIDENCE" in body and "PRIVATE_EVIDENCE" not in body
        assert state["memory"]["engine"] == "personal-v1"
        assert state["memory"]["status"] == "indexed"

def test_headless_memory_lab_approval_and_rollback(tmp_path):
    import os
    from pathlib import Path
    import subprocess
    import sys
    launcher = Path(__file__).resolve().parents[1] / "vivian.py"
    root = tmp_path / "project"
    root.mkdir()
    requests = [{"op":"experiment"}, {"op":"activate", "report":1, "engine":"personal-v1"},
                {"op":"activate", "report":1, "engine":"personal-v1", "confirm":True},
                {"op":"catalog"}, {"op":"rollback", "confirm":True}, {"op":"rebuild", "confirm":True}]
    p = subprocess.run([sys.executable, "-I", "-B", "-X", "utf8", str(launcher), "--workspace", str(root)],
                       env={**os.environ, "VIVIAN_HOME":str(tmp_path / "home")}, cwd=tmp_path, timeout=30,
                       text=True, encoding="utf8", capture_output=True, check=True,
                       input="".join(json.dumps(r)+"\n" for r in requests))
    report, denied, approved, catalog, rollback, rebuilt = map(json.loads,p.stdout.splitlines())
    assert report["data"]["id"] == 1
    assert not denied["ok"] and approved["ok"]
    assert catalog["data"]["memory_engine"] == "personal-v1"
    assert rollback["data"] == "sparse" and rebuilt["data"] == 0

def test_skips_secret_before_optional_review(tmp_path, monkeypatch):
    from vivian_agent.extensions.agents.vivian import memory_for
    root = tmp_path / "local"
    with _ModelServer([_Completion("API_KEY=FAKE_TEST_03")]) as model:
        configure(monkeypatch, tmp_path, model)
        monkeypatch.setenv("VIVIAN_LEARN", "1")
        state, _ = run_turn(WorkbenchService(root), "测试")
        assert state["memory"]["status"] == "excluded"
        assert len(model.captured()) == 1
        with pytest.raises(KeyError):
            memory_for(tmp_path / "data", root).source(state["turn_id"])
