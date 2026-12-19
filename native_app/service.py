"""
PySide6 外壳的后端服务生命周期：复用 18700，必要时启动 vivian_agent.ui.shell --serve-only。

所属层：桌面外壳（native_app）。
上游调用者：main.py。
下游依赖：vivian_agent.ui.shell（子进程）、HTTP /api/health。
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
import urllib.request

from native_app.session import local_request
from pathlib import Path

# 端口可用 M9_SERVICE_PORT 覆盖：只给"隔离验证/多实例"用，正式启动仍是 18700。
from vivian_agent.config import DEFAULT_PORT as PORT
HEALTH = f"http://127.0.0.1:{PORT}/api/health"


def health_ok(timeout: float = 1.5) -> bool:
    """18700 是否已有可用服务。"""
    try:
        with urllib.request.urlopen(local_request(HEALTH), timeout=timeout) as response:
            return response.status == 200
    except Exception:  # noqa: BLE001
        return False


def ensure_service(workspace: Path, log_path: Path, timeout_s: float = 60.0) -> subprocess.Popen | None:
    """
    确保服务在跑。

    返回：
        我们启动的进程；已有外部服务时返回 None（退出时不去杀别人的服务）。
    """
    if health_ok():
        return None
    log_path.parent.mkdir(parents=True, exist_ok=True)
    env = dict(os.environ)
    env.setdefault("PYTHONUTF8", "1")
    env["PYTHONPATH"] = str(workspace) + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
    # RAVEN_HOME 必须钉到工作区副本自己的 .raven-home：否则宿主会去写 C:\Users\<用户>\.raven，
    # 在沙箱里直接 PermissionError(WinError 5)，在真实桌面也会和用户全局配置互相踩（run.ps1 同理）。
    env.setdefault("RAVEN_HOME", str(workspace / "raven" / ".raven-home"))
    log_handle = log_path.open("a", encoding="utf-8")
    creationflags = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0) if os.name == "nt" else 0
    process = subprocess.Popen(
        [sys.executable, "-m", "vivian_agent.ui.shell", "--serve-only", "--port", str(PORT)],
        cwd=str(workspace),
        env=env,
        stdout=log_handle,
        stderr=subprocess.STDOUT,
        creationflags=creationflags,
    )
    log_handle.close()
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        if health_ok():
            return process
        if process.poll() is not None:
            raise RuntimeError(f"服务进程提前退出：{process.returncode}（日志 {log_path}）")
        time.sleep(0.4)
    stop_service(process)
    raise RuntimeError(f"服务在 {timeout_s:.0f}s 内没有就绪（日志 {log_path}）")


def stop_service(process: subprocess.Popen | None) -> None:
    """停掉我们启动的服务进程及其宿主子进程树（外部复用的不动）。"""
    if process is None or process.poll() is not None:
        return
    if os.name == "nt":
        subprocess.run(["taskkill", "/PID", str(process.pid), "/T", "/F"], capture_output=True, check=False)
    else:
        process.terminate()


def fetch_json(path: str, timeout: float = 4.0) -> dict:
    """读取本地服务 JSON。"""
    with urllib.request.urlopen(local_request(f"http://127.0.0.1:{PORT}{path}"), timeout=timeout) as response:
        return json.loads(response.read().decode("utf-8"))


def fetch_notes() -> list[dict]:
    """GET /api/notes；失败返回空列表（由主窗口显示错误，不白屏）。"""
    try:
        data = fetch_json("/api/notes")
        return list(data.get("notes") or []) if data.get("ok") else []
    except Exception:  # noqa: BLE001
        return []


def post_json(path: str, payload: dict, timeout: float = 8.0) -> dict:
    """POST 本地服务并读回 JSON（写操作统一用 JSON 体，和网页前端同一个契约）。"""
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    request = urllib.request.Request(
        f"http://127.0.0.1:{PORT}{path}",
        data=data,
        method="POST",
        headers={"content-type": "application/json"},
    )
    with urllib.request.urlopen(local_request(request), timeout=timeout) as response:
        return json.loads(response.read().decode("utf-8"))


def fetch_note(note_id: str) -> dict | None:
    """GET /api/notes/<id>：读回一篇笔记（自检用来证明"服务端真的落盘了"）。"""
    try:
        data = fetch_json("/api/notes/" + note_id)
    except Exception:  # noqa: BLE001 - 离线时返回 None 由调用方标注
        return None
    return data.get("note") if data.get("ok") else None


def delete_note(note_id: str) -> bool:
    """DELETE /api/notes/<id>：自检收尾时删掉自己建的测试笔记（不留在用户数据里）。"""
    try:
        request = urllib.request.Request(f"http://127.0.0.1:{PORT}/api/notes/{note_id}", method="DELETE")
        with urllib.request.urlopen(local_request(request), timeout=8) as response:
            data = json.loads(response.read().decode("utf-8"))
    except Exception:  # noqa: BLE001 - 清理失败只记日志，不影响证据
        return False
    return bool(data.get("ok"))


def service_workspace() -> str:
    """GET /api/health 里的 workspace（证据里写清笔记到底落在哪个工作区）。"""
    try:
        return str(fetch_json("/api/health").get("workspace") or "")
    except Exception:  # noqa: BLE001
        return ""


def create_note(title: str = "") -> dict | None:
    """
    新建一篇真实笔记（POST /api/notes），返回服务端的 {meta, tabs, plugins}。

    返回：
        新笔记字典；服务不可达 / 业务失败时返回 None（由调用方给用户提示，不抛异常）。
    """
    try:
        data = post_json("/api/notes", {"title": title})
    except Exception:  # noqa: BLE001 - 服务离线时热键不能把进程带崩
        return None
    if not data.get("ok"):
        return None
    note = data.get("note")
    return note if isinstance(note, dict) else None
