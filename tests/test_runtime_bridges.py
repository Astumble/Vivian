"""将假模型放在临时目录，验证真实 worker 管道、拒绝与取消。"""
from pathlib import Path
import sys
from uuid import uuid4
import pytest
from native_app.minimal_adapter import MinimalAdapter
from vivian_agent.workbench.api import WorkbenchService


def prepare(project: Path):
    """最小宿主仅模拟工具提议，禁止访问外部配置。"""
    pkg = project / "agent"
    pkg.mkdir(parents=True)
    (pkg / "__init__.py").write_text("")
    (pkg / "prompts.py").write_text('SYSTEM_PROMPT = "test"')
    (pkg / "config.py").write_text("""
DEMO_MODE = False
MAX_TOOL_STEPS = 1
MODEL_NAME = "mock"
def read_api_key():
    return True
""")
    (pkg / "llm_client.py").write_text("""
LLMClientError = ValueError
DemoLLMClient = create_llm_client = object
""")
    (pkg / "agent.py").write_text("""
class Agent:
    def __init__(self, dispatch_tool, **kwargs):
        self.dispatch = dispatch_tool
    def chat(self, prompt):
        import json
        args = {"path": "test.txt", "content": "demo"}
        return self.dispatch("write_file", json.dumps(args) if "string-form" in prompt else args)
""")
    (project / "System_tools.py").write_text("""
TOOLS = []
def set_workspace_root(folder):
    global root
    root = folder
    return folder
def dispatch_tool(name, args):
    import json
    if isinstance(args, str):
        args = json.loads(args)
    (root / args["path"]).write_text(args["content"])
    return '{"ok":true}'
""")


@pytest.mark.parametrize("choice", ["allow", "deny", "cancel", "revoke"])
def test_runtime_minimal(tmp_path, choice, monkeypatch):
    """审批前不写盘，权限变化阻止之前的批准。"""
    project = tmp_path / "provider"
    prepare(project)
    adapter = MinimalAdapter(project, sys.executable, tmp_path, demo=False)
    wb = WorkbenchService(tmp_path, adapters={"minimal": adapter})
    note = wb.create_note({"title": "demo"})["note"]["meta"]["id"]
    req = dict(agent="minimal-turn", note_id=note, prompt="string-form" if choice == "allow" else "ok", confirm=True, idempotency_key=str(uuid4()))
    key = wb.turns.start(req)["turn_id"]
    runtime = wb.turns.active(key)
    target = tmp_path / "agent_workspace/test.txt"
    events = []
    for e in runtime.stream(key):
        events.append(e["type"])
        if e["type"] == "ApprovalRequested":
            assert not target.exists()
            if choice == "cancel":
                runtime.cancel(key)
            else:
                if choice == "revoke":
                    monkeypatch.setattr(wb.zones, "enforce", lambda *a, **kw: {"allowed": False})
                runtime.approve(key, e["data"]["tool_call_id"], "deny" if choice == "deny" else "allow")
    assert "ApprovalRequested" in events
    assert events.count("TurnFinished") == 1
    assert target.exists() == (choice == "allow")
    expected = {"cancel": "cancelled", "revoke": "failed"}.get(choice, "completed")
    assert wb.turns.snapshot(key)["status"] == expected


def test_runtime_minimal_cancel_blocked_process(tmp_path, monkeypatch):
    import time
    import subprocess
    project = tmp_path / "provider"
    prepare(project)
    (project / "agent/agent.py").write_text("""
class Agent:
    def __init__(self, **kwargs): pass
    def chat(self, prompt):
        import time
        from pathlib import Path
        Path("entered").touch()
        time.sleep(15)
        return "too late"
""")
    adapter = MinimalAdapter(project, sys.executable, tmp_path, demo=False)
    wb = WorkbenchService(tmp_path, adapters={"minimal": adapter})
    note = wb.create_note({"title": "demo"})["note"]["meta"]["id"]
    children = []
    original = subprocess.Popen

    def capture(*args, **kwargs):
        children.append(original(*args, **kwargs))
        return children[-1]

    monkeypatch.setattr(subprocess, "Popen", capture)
    key = wb.turns.start(dict(agent="minimal-turn", note_id=note, prompt="offline", confirm=True,
                              idempotency_key=str(uuid4())))["turn_id"]
    rt = wb.turns.active(key)
    try:
        for _ in range(200):
            if (project / "entered").exists():
                break
            time.sleep(.025)
        assert (project / "entered").exists()
        rt.cancel(key)
        assert children[0].wait(timeout=4) != 0
        assert [e["type"] for e in rt.stream(key)] == ["TurnStarted", "TurnFinished"]
        assert wb.turns.snapshot(key)["status"] == "cancelled"
    finally:
        wb.turns.shutdown()
