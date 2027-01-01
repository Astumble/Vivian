"""A workbench turn and a separate headless process must agree on source identity."""
import json
import os
from pathlib import Path
import subprocess
import sys

from test_commands_runtime import _ModelServer, _Completion
from test_workbench import configure, run_turn
from vivian_agent.application.memory_v7 import MEMORY, Registry, sqlite_memory
from vivian_agent.workbench.api import WorkbenchService


def test_workbench_and_cli_use_same_source(tmp_path, monkeypatch):
    root = tmp_path / "独立目录"
    calls = []

    def store(ctx):
        calls.append(ctx.scope.project_id)
        return sqlite_memory(ctx)

    registry = Registry().register(MEMORY, store).freeze()
    with _ModelServer([_Completion("首字延迟约两秒")]) as model:
        configure(monkeypatch, tmp_path, model)
        wb = WorkbenchService(root, memory_registry=registry)
        turn, events = run_turn(wb, "首字延迟的测量结果")
        assert turn["status"] == "completed" and events[-1]["type"] == "TurnFinished"
    assert len(calls) == 1
    key = turn["turn_id"]
    requests = [{"op": "catalog"}, {"op": "search", "query": "首字延迟"},
                {"op": "source", "id": key}]
    launcher = Path(__file__).resolve().parents[2] / "vivian.py"
    proc = subprocess.run([sys.executable, "-I", "-B", "-X", "utf8", str(launcher),
                           "--workspace", str(root)], cwd=tmp_path, env=dict(os.environ),
                          input="".join(json.dumps(r)+"\n" for r in requests),
                          text=True, encoding="utf8", capture_output=True, check=True, timeout=30)
    catalog, hits, source = [json.loads(row)["data"] for row in proc.stdout.splitlines()]
    assert catalog["version"] == "0.8.3"
    assert catalog["project"] == calls[0] == source["project"]
    assert hits[0]["id"] == key == source["id"]
    assert source["messages"][1]["text"] == "首字延迟约两秒"
    assert catalog["memory_engine"] == turn["memory"]["engine"] == "sparse"
