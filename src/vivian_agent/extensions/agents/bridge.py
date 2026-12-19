"""适配原同步宿主及独立 Minimal worker，不假造上游的流式输出。"""
import json
import os
import queue
import subprocess
import threading
import time
import uuid
from functools import partial
from pathlib import Path

from vivian_agent.workbench.adapters import TurnRequest, note_input
from vivian_agent.workbench.agent_areas import directory, plain


def register_bridges(service):
    """保留旧选项，只有已安装的适配器才增加对应任务能力。"""
    adapters = service.wb.flows.adapters
    service.register("raven-turn", "Raven · 单回合（不能中断）", partial(host, service.wb), False)
    for name, label in (("minimal", "Minimal · 逐次审批"), ("minimal_demo", "Minimal · 离线任务")):
        adapter = adapters.get(name)
        if adapter and hasattr(adapter, "python") and hasattr(adapter, "project"):
            service.register(name + "-turn", label, partial(minimal, service.wb, adapter))


def host(wb, job, request):
    """仅在得到明确确认后调用宿主。上游只支持整轮响应。"""
    note = wb.notes.read(request["note_id"])
    meta = note["meta"]
    req = TurnRequest(note_input(note, request["prompt"]), "note:" + meta["id"],
                      meta.get("model", ""), meta.get("provider", ""))
    result = wb.flows.adapters["host"].run_turn(req)
    if not result["ok"]:
        raise RuntimeError()
    job.emit("TextDelta", text=result["text"])


def allowed(wb, job, root):
    """每次工具请求复核路径、权限区与绑定目录。"""
    scope = job.check()
    note_id, _, area = scope[:3]
    meta = wb.notes.read_meta(note_id)
    folder = directory(area)
    if plain(wb.workspace / folder) != root or not wb.zones.enforce(meta, "write_path", path=folder)["allowed"]:
        raise PermissionError()
    return scope


def minimal(wb, adapter, job, request):
    """只控制自己启动的 worker，退出时不影响其他模型进程。"""
    while not wb.notes.area_lock.acquire(timeout=.1):
        job.boundary()
    try:
        job.boundary()
        run_worker(wb, adapter, job, request)
    finally:
        wb.notes.area_lock.release()


def run_worker(wb, adapter, job, request):
    """在目录锁内执行，避免执行期间发生工作区整合。"""
    note = wb.notes.read(request["note_id"])
    root = plain(wb.workspace / directory(note["meta"].get("agent_area", "")))
    scope = allowed(wb, job, root)
    root.mkdir(parents=True, exist_ok=True)
    worker = Path(__file__).resolve().with_name("minimal_worker.py")
    if not worker.is_file():
        from native_app import minimal_adapter
        worker = Path(minimal_adapter.__file__).with_name("minimal_worker.py")
    data = dict(root=str(root), demo=adapter.simulated, text=note_input(note, request["prompt"]), history=[])
    if not adapter.simulated and getattr(adapter, "providers", None):
        data["profile"] = adapter.providers.worker_config()
    job.boundary()
    env = {k: v for k, v in os.environ.items() if not k.startswith(("FUSION_DESKTOP_", "QTWEBENGINE_", "_PYI_"))}
    with subprocess.Popen([str(adapter.python), "-I", "-B", "-X", "utf8", str(worker), str(adapter.project),
                           "--events"], env=env, cwd=adapter.project, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                          stderr=subprocess.DEVNULL, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)) as child:
        try:
            with job.interruptible(child.kill):
                consume(child, data, wb, job, root, scope)
        finally:
            if child.poll() is None:
                child.kill()


def consume(child, data, wb, job, root, scope):
    send(child, data)
    for message in messages(child, job):
        if message.get("tool"):
            authorize(child, message, wb, job, root, scope)
        elif "result" in message:
            job.emit("ToolResult", **message["result"])
        elif message.get("ok"):
            job.emit("TextDelta", text=message["text"])
            return
        else:
            raise RuntimeError()
    raise RuntimeError()


def send(child, data):
    """每个控制包占一行，不将密钥写入文件。"""
    child.stdin.write(json.dumps(data).encode() + b"\n")
    child.stdin.flush()


def messages(child, job):
    """管道读取在专用线程进行，取消不会卡在 readline。"""
    inbox: queue.Queue[bytes | None] = queue.Queue()

    def pump():
        """读取独立子进程的消息。"""
        try:
            for line in child.stdout:
                inbox.put(line)
        finally:
            inbox.put(None)

    threading.Thread(target=pump, daemon=True).start()
    deadline = time.monotonic() + 280
    while time.monotonic() < deadline:
        job.boundary()
        try:
            raw = inbox.get(timeout=.1)
        except queue.Empty:
            continue
        if raw is None:
            break
        yield json.loads(raw)


def authorize(child, message, wb, job, root, scope):
    """审批绑定工具与参数；传输结果与工具输出分离。"""
    name = message["tool"]
    params = message["arguments"]
    if name not in {"list_files", "read_file", "write_file"} or allowed(wb, job, root) != scope:
        raise PermissionError()
    key = uuid.uuid4().hex
    if not isinstance(params, dict):
        raise ValueError("invalid tool arguments")
    path = params.get("path", ".")
    if not isinstance(path, str) or any(ord(c) < 32 for c in path):
        raise ValueError("invalid tool path")
    if name == "write_file":
        path += " · 写入内容预览\n" + str(params.get("content", ""))[:1200]
    info = dict(tool_call_id=key, name=name, description=f"{name} · {path}")
    job.emit("ToolCallRequested", **info)
    yes = name == "list_files" or job.ask(info, json.dumps(params, sort_keys=True), scope)
    job.boundary()
    if allowed(wb, job, root) != scope:
        raise PermissionError()
    with job.lock:
        job.boundary()
        send(child, {"allow": yes, "id": key})
