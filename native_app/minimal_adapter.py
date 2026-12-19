"""Bridge the desktop to the local minimal_agent checkout without a second HTTP server."""
import json
import os
from pathlib import Path
import subprocess
from vivian_agent.config import minimal_paths
from native_app.providers import SessionProviders
import threading


class MinimalAdapter:
    tool_directory = "agent_workspace"

    def __init__(self, project, python, workspace, *, demo):
        self.project = Path(project).resolve()
        self.python = Path(python)
        self.root = Path(workspace).resolve() / self.tool_directory
        self.simulated = demo
        self.providers = None if demo else SessionProviders()
        self.label = "Minimal · 离线演示" if demo else "Minimal · 模型对话"
        self._history = {}
        self._lock = threading.Lock()

    def run_turn(self, request):
        # Only the agent's user/assistant pairs cross turns. A new process picks
        # up changes to the learning project and its .env without restarting Qt.
        with self._lock:
            root = self.root.parent / request.directory if request.directory else self.root
            profile = self.providers.worker_config() if self.providers else None
            target = (profile["name"], profile["model"]) if profile else None
            key = (request.session_id, str(root), target)
            if root.resolve() != root or not root.resolve().is_relative_to(self.root.parent):
                return {"ok": False, "error": "agent_workspace 不能重定向到其他目录。"}
            data = {"text": request.text, "history": self._history.get(key, []),
                    "demo": self.simulated, "root": str(root), "profile": profile}
            worker = Path(__file__).with_name("minimal_worker.py")
            try:
                process = subprocess.run(
                    [str(self.python), "-I", "-B", "-X", "utf8", str(worker), str(self.project)],
                    cwd=self.project, input=json.dumps(data).encode(), stdout=subprocess.PIPE,
                    stderr=subprocess.DEVNULL, timeout=280,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                    env={k: v for k, v in os.environ.items() if not k.startswith(
                        ("FUSION_DESKTOP_SESSION", "QTWEBENGINE_", "_PYI_"))},
                )
                result = json.loads(process.stdout)
            except subprocess.TimeoutExpired:
                return {"ok": False, "error": "Minimal Agent 响应超时，请检查网络和工具目录后重试。"}
            except (OSError, ValueError):
                return {"ok": False, "error": "无法启动 Minimal Agent，请检查源码路径和 Python 环境。"}
            if result.get("ok"):
                self._history[key] = result.pop("history")
            return result


def minimal_adapters(workspace):
    project, python = minimal_paths()
    if not (project / "agent/agent.py").is_file():
        return {}
    return {name: MinimalAdapter(project, python, workspace, demo=demo)
            for name, demo in (("minimal", False), ("minimal_demo", True))}
