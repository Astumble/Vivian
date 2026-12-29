"""Acceptance at the two real process boundaries, with a loopback-only model."""
from contextlib import contextmanager
import json
import os
from pathlib import Path
import subprocess
import sys
import time
from threading import Timer
from uuid import uuid4

import httpx
import pytest
from test_commands_runtime import _Completion, _ModelServer
from test_workbench import configure
from vivian_agent.application.memory_v7.release import ReleaseLab
from vivian_agent.extensions.agents.vivian import project_id

LAUNCHER = Path(__file__).resolve().parents[2] / "vivian.py"


@pytest.fixture
def project(tmp_path, monkeypatch):
    root, home = tmp_path / "合成工程", tmp_path / "data"
    root.mkdir()
    home.mkdir()
    for key in list(os.environ):
        if key.startswith("VIVIAN_"):
            monkeypatch.delenv(key)
    monkeypatch.setenv("VIVIAN_HOME", str(home))
    lab = ReleaseLab.create(home / "memory.sqlite", project_id(root))
    lab.memory.record("a", "青铜风铃", "青铜风铃")
    lab.memory.record("b", "蓝色夜灯", "灯罩")
    lab.memory.record("c", "林间小径", "山谷")
    lab.memory.record("hidden", "青铜风铃", "隐藏正文", privacy=3)
    return root, lab


def switch(lab, mode="bundle"):
    report = lab.stage(mode, query="青铜风铃 青铜风铃", expected="a", rebuild=True)
    return lab.activate(report, lab.simulate_approval(report, confirm=True))


@contextmanager
def host(root, *args):
    cmd = [sys.executable, "-I", "-B", "-X", "utf8", str(LAUNCHER), "--workspace", str(root), *args]
    with subprocess.Popen(cmd, cwd=root.parent, encoding="utf8", stdin=subprocess.PIPE,
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE) as process:
        timer = Timer(90, process.kill)
        timer.start()
        try:
            yield process
        finally:
            timer.cancel()
            if "--workbench" in args and process.poll() is None:
                process.terminate()
            process.stdin.close()
            process.wait(timeout=15)


@contextmanager
def stdio(root, *args):
    with host(root, *args) as process:
        def send(op, *, fail=False, **payload):
            process.stdin.write(json.dumps(dict(op=op, **payload)) + "\n")
            process.stdin.flush()
            row = process.stdout.readline()
            assert row, process.stderr.read()
            reply = json.loads(row)
            assert reply["ok"] is not fail, reply
            return reply if fail else reply["data"]
        yield send


def test_cold_recall_and_rollback(project):
    root, lab = project
    switch(lab)
    with stdio(root, "--rehearsal") as call:
        result = call("recall", query="青铜风铃 青铜风铃")
        assert result["engine"] == "bundle" and result["revision"] == 1
        assert result["hits"][0]["id"] == "a"
        assert "tree" in result["hits"][0]["routes"] and "隐藏正文" not in str(result)
        assert call("rollback", confirm=True, revision=0, fail=True)["error"] == "PermissionError"
        assert call("rollback", confirm=True, revision=1) == "sparse"
        assert call("recall", query="青铜风铃")["engine"] == "sparse"
    assert lab.status()["revision"] == 2


@contextmanager
def workbench(root):
    with host(root, "--workbench", "--rehearsal") as server:
        url = server.stdout.readline().strip()
        assert "http://127.0.0.1:" in url, server.stderr.read()
        with httpx.Client(base_url=url.split()[-1] + "api/v1/", trust_env=False, timeout=15) as client:
            def send(op, **data):
                turn = data.get("turn_id", "")
                path = {"note": "notes", "status": f"turns/{turn}", "start": "turns",
                        "cancel": f"turns/{turn}/cancel", "approve": "approvals/" + data.pop("tool_call_id", "")}
                if op == "start":
                    data["agent"] = "vivian"
                response = client.get(path[op]) if op == "status" else client.post(path[op], json=data)
                reply = response.json()
                assert reply["ok"], reply
                return reply["data"]
            yield send


def turn(call, prompt, decision=None, on_wait=None):
    note = call("note", title="合成验收", kind="chat")["note"]["meta"]["id"]
    state = call("start", note_id=note, prompt=prompt, idempotency_key=str(uuid4()), confirm=True)
    deadline = time.monotonic() + 45
    handled = False
    while state["status"] in {"created", "running", "waiting"}:
        assert time.monotonic() < deadline, state
        key = state["turn_id"]
        if state["status"] == "waiting" and not handled:
            assert decision and "sample.txt" in state["pending"]["description"]
            if on_wait:
                on_wait(state)
            if decision == "cancel":
                call("cancel", turn_id=key)
            else:
                call("approve", turn_id=key, tool_call_id=state["pending"]["tool_call_id"], decision=decision)
            handled = True
        time.sleep(.08)
        state = call("status", turn_id=key)
    assert handled == bool(decision), state
    return state


def write_request():
    return _Completion("", tool_call=("write", {"file_path": "sample.txt", "content": "verified"}))


def test_http_then_stdio_feedback_and_recovery(project, tmp_path, monkeypatch, record_property):
    root, lab = project
    switch(lab)
    with _ModelServer([write_request(), _Completion("风铃验收完成"), _Completion("复查完成")]) as model:
        configure(monkeypatch, tmp_path, model)
        monkeypatch.setenv("VIVIAN_LEARN", "1")
        monkeypatch.setenv("VIVIAN_REVIEW_MAX_MICRO", "2")
        with workbench(root) as http:
            first = turn(http, "青铜风铃 青铜风铃", "allow")
        assert first["status"] == "completed" and first["memory"]["status"] == "indexed", first
        assert first["memory"]["engine"] == "bundle" and first["memory"]["revision"] == 1
        assert "a" in first["memory"]["presented"] and first["memory"]["review_skipped"] == "call_limit"
        assert (root / "sample.txt").read_text("utf8") == "verified"
        key = first["turn_id"]
        with stdio(root, "--rehearsal") as cli:
            assert cli("catalog")["workspace"] == str(root)
            assert cli("source", id=key)["messages"][1]["text"] == "风铃验收完成"
            reply = cli("recall", query="风铃验收完成")
            assert reply["engine"] == "sparse" and reply["fallback"] == "STALE_PROFILE"
            assert reply["hits"][0]["id"] == key
            event = cli("feedback", id=key, positive="a", negative="b", confirm=True)
            evidence = cli("evidence", id=key)
            assert evidence["a"] > 0 > evidence["b"]
            cli("retract", event=event, confirm=True)
            assert cli("evidence", id=key) == {}
            second = turn(cli, "风铃验收完成")
            assert second["status"] == "completed" and key in second["memory"]["presented"]
            assert second["memory"]["engine"] == "sparse" and second["memory"]["fallback"] == "STALE_PROFILE"
            assert cli("rollback", revision=1, confirm=True) == "sparse"
            assert cli("source", id=second["turn_id"])["messages"][1]["text"] == "复查完成"
        bodies = model.captured()
        assert len(bodies) == 3
        assert key in json.dumps(bodies[-1]["messages"])
        assert "隐藏正文" not in json.dumps(bodies, ensure_ascii=False)
        assert "合成工程" in json.dumps(bodies[0], ensure_ascii=False)
        assert first["memory"]["algorithm"] == "fusion-v22"
        for label, state in (("http", first), ("stdio", second)):
            fields = ("engine", "algorithm", "revision", "index_generation", "fallback", "review_skipped")
            record_property(label, {k: state["memory"][k] for k in fields})
        record_property("requests", len(bodies))
        record_property("after_rollback", lab.status()["mode"])


@pytest.mark.parametrize("outage", ["no_model", "disconnected"])
def test_failed_chat_preserves_local_recall(project, monkeypatch, outage):
    import socket
    root, lab = project
    with socket.socket() as closed_port:
        closed_port.bind(("127.0.0.1", 0))
        if outage == "disconnected":
            monkeypatch.setenv("VIVIAN_API_KEY", "keyless-offline")
            monkeypatch.setenv("VIVIAN_BASE_URL", f"http://127.0.0.1:{closed_port.getsockname()[1]}")
        with stdio(root) as cli:
            state = turn(cli, "青铜风铃")
            assert state["status"] == "failed" and not state["text"]
            assert state["memory"]["status"] == "local_only"
            assert state["memory"]["available"] == ["a"]
            assert cli("source", id=state["turn_id"], fail=True)["error"] == "KeyError"
            result = cli("recall", query="青铜风铃")
            assert result["engine"] == "sparse" and [h["id"] for h in result["hits"]] == ["a"]


@pytest.mark.parametrize("entry,decision", [("http", "cancel"), ("stdio", "deny"),
                                             ("stdio", "cancel"), ("stdio", "allow")])
def test_approval_boundary(project, tmp_path, monkeypatch, entry, decision):
    root, lab = project
    scheduler = lab.memory.scheduler
    scheduler.enqueue("index", "organize", offline=True)
    with _ModelServer([write_request(), _Completion("处理完毕", allow_disconnect=True)]) as model:
        configure(monkeypatch, tmp_path, model)

        def on_wait(state):
            from vivian_agent.application.memory_v7.integration import advance_background
            assert advance_background(lab.memory, [state], lambda *_: pytest.fail("background ran")) == "approval"
            assert scheduler.status("index")["cursor"] == 0
        with (workbench(root) if entry == "http" else stdio(root, "--rehearsal")) as client:
            result = turn(client, "写入验收文件", decision, on_wait)
        assert (root / "sample.txt").exists() == (decision == "allow")
        assert not (tmp_path / "sample.txt").exists()
        key = result["turn_id"]
        if decision == "cancel":
            assert result["status"] == "cancelled"
            with pytest.raises(KeyError):
                lab.memory.source(key)
        else:
            assert result["status"] == "completed"
            assert lab.memory.source(key)["messages"][1]["text"] == "处理完毕"
        from vivian_agent.application.memory_v7.integration import advance_background
        assert advance_background(lab.memory, [result], lambda *_: None) == "done"


def test_pending_writer_serves_sparse_and_two_writers_serialize(project):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier
    root, lab = project
    switch(lab, "plugin")
    def candidate():
        r = lab.stage("bundle", query="青铜风铃 青铜风铃", expected="a", rebuild=True)
        return r, lab.simulate_approval(r, confirm=True)
    plans = [candidate(), candidate()]
    start = Barrier(2)
    def attempt(plan):
        writer = ReleaseLab.open(lab.memory.path, lab.memory.project)
        start.wait(timeout=10)
        try:
            return writer.begin_switch(*plan)
        except PermissionError as error:
            assert str(error) == "SWITCH_PENDING"
            return None
    with ThreadPoolExecutor(max_workers=2) as executor:
        tickets = list(executor.map(attempt, plans))
    assert tickets.count(None) == 1
    with stdio(root, "--rehearsal") as cli:
        result = cli("recall", query="青铜风铃")
        assert result["engine"] == "sparse" and result["fallback"] == "SWITCH_IN_PROGRESS"
        assert result["hits"][0]["id"] == "a"
        lab.finish_switch(next(t for t in tickets if t))
        result = cli("recall", query="青铜风铃 青铜风铃")
        assert result["engine"] == "bundle" and result["revision"] == 2
        assert cli("activate", engine="personal-v1", report=1, confirm=True, fail=True)["error"] == "PermissionError"


def test_missing_local_encoder_returns_filtered_sparse(project, tmp_path):
    from vivian_agent.application.memory_v7 import Context, encoder
    from vivian_agent.extensions.agents.vivian import project_scope
    root, lab = project
    context = Context(lab.memory.path, project_scope(root), {})
    missing = encoder.local_bge(context, tmp_path / "absent", revision="offline")
    result = lab.memory.dense.search("青铜风铃", missing)
    assert result["fallback"] == "MODEL_MISSING"
    assert [h["id"] for h in result["hits"]] == ["a"]
    assert set(result["hits"][0]["routes"]) == {"sparse"}


def test_catalog_and_vector_status_follow_serving_generation(project):
    root, lab = project
    switch(lab, "plugin")
    original = lab.status()["index"]
    lab.stage("bundle", query="青铜风铃 青铜风铃", expected="a", rebuild=True)
    with stdio(root, "--rehearsal") as cli:
        assert cli("vector_status") == original
        assert cli("catalog")["rehearsal"]["revision"] == 1
        query = cli("recall", query="青铜风铃 青铜风铃")
        assert query["algorithm"] == "dense-v17"
        assert query["index_generation"] == original["index_generation"]
    with stdio(root) as cli:
        catalog = cli("catalog")
        assert "rehearsal" not in catalog and catalog["memory_engine"] == "sparse"


def test_rehearsal_refuses_external_model_or_ordinary_database(project, monkeypatch, tmp_path):
    root, lab = project
    monkeypatch.setenv("VIVIAN_API_KEY", "keyless-offline")
    monkeypatch.setenv("VIVIAN_BASE_URL", "https://example.invalid")
    with host(root, "--rehearsal") as process:
        assert process.wait(timeout=15) != 0
        assert "本机回环" in process.stderr.read()
    monkeypatch.delenv("VIVIAN_API_KEY")
    monkeypatch.setenv("VIVIAN_HOME", str(tmp_path / "ordinary"))
    with stdio(root) as cli:
        assert cli("catalog")["memory_engine"] == "sparse"
    with host(root, "--rehearsal") as process:
        assert process.wait(timeout=15) != 0
        assert "NOT_THIS_LAB" in process.stderr.read()


def test_scheduling_respects_all_live_turns(project):
    from vivian_agent.application.memory_v7.integration import advance_background
    _, lab = project
    lab.memory.scheduler.enqueue("organize", "organize", offline=True)
    events = []
    def run(job, step):
        events.append((job, step))
    assert advance_background(lab.memory, [{"status": "completed"}, {"status": "running"}], run) == "busy"
    assert advance_background(lab.memory, [{"status": "waiting"}, {"status": "cancelling"}], run) == "cancel"
    assert advance_background(lab.memory, [{"status": "unknown"}], run) == "busy"
    assert not events
    assert advance_background(lab.memory, [], run) == "done"
    assert events == [("organize", 0)]
