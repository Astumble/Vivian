"""Local Jingyu bridge. No caller-supplied hosts, commands or paths."""
import http.client
import json
import os
from pathlib import Path
import subprocess
import sys
from threading import Lock

PORT = 61942
DEFAULT_HOME = Path(r"D:\Tools\jingyu\jingyu-live2d-agent-1.5.0")
_start = Lock()


def probe():
    # Windows loopback refusal can take just over two seconds on a closed port.
    conn = http.client.HTTPConnection("127.0.0.1", PORT, timeout=5)
    try:
        try:
            conn.connect()
        except ConnectionRefusedError:
            return "offline"
        conn.request("GET", "/api/state")
        response = conn.getresponse()
        if response.status == 200:
            state = json.loads(response.read(4 * 1024 * 1024))
            if (isinstance(state, dict) and state.get("bridge") == "online"
                    and state.get("version") == "1.5.0" and "rendererReady" in state):
                return "ready"
    except (ValueError, OSError, http.client.HTTPException):
        pass
    finally:
        conn.close()
    return "unavailable"


def launch():
    home = Path(os.getenv("FUSION_JINGYU_HOME") or DEFAULT_HOME)
    if not home.is_absolute() or not (home / "launch.py").is_file():
        return False
    # Do not pass desktop session, debug port, provider keys or PyInstaller settings.
    allowed = {"SYSTEMROOT", "WINDIR", "TEMP", "TMP", "USERPROFILE", "APPDATA",
               "LOCALAPPDATA", "PATH", "PROGRAMDATA", "PROGRAMFILES", "PATHEXT"}
    env = {k: v for k, v in os.environ.items() if k.upper() in allowed}
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    python = ["py.exe", "-3"] if getattr(sys, "frozen", False) else [sys.executable]
    try:
        result = subprocess.run(
            [*python, str(home / "launch.py"), "--no-browser", "--port", str(PORT)],
            cwd=home, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            timeout=24, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), env=env,
        )
        return result.returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def connect():
    with _start:
        status = probe()
        if status == "offline" and launch():
            status = probe()
    if status == "ready":
        return {"ok": True}
    if status == "unavailable":
        return {"ok": False, "error": f"{PORT} 端口上的服务未通过鲸语 1.5.0 检查。请检查端口占用。"}
    return {"ok": False, "error": "鲸语未启动。请检查模型目录，或运行鲸语的 Start-Beta.cmd 后重试。"}
