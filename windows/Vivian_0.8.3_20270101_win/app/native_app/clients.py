"""Trusted installed CLIs. No shell commands, desktop tokens or API keys in argv."""
import os
from pathlib import Path
import re
import subprocess
import time
from functools import partial
from native_app.client_events import collect, supported

from vivian_agent.workbench.agent_areas import directory, plain


def executable(name):
    """Exclude the current directory, relative PATH entries and arbitrary shell wrappers."""
    for entry in os.get_exec_path() + [str(Path.home() / ".local" / "bin")]:
        base = Path(entry)
        if not base.is_absolute() or base == Path.cwd():
            continue
        path = base / (name + ".exe")
        if path.is_file():
            return str(path.resolve())
    return ""


def discover():
    found = {}
    node = executable("node")
    npm = Path(os.environ.get("APPDATA", "")) / "npm" / "node_modules"
    for key, name, label, module in (
        ("codex", "codex", "Codex CLI", "@openai/codex/bin/codex.js"),
        ("claude", "claude", "Claude Code", "@anthropic-ai/claude-code/cli.js"),
        ("dsh", "dsh", "Vivian 兼容模式（外部 CLI）", "@deepseek-ai/dsh/lib/bin.js"),
    ):
        native = executable(name)
        if native:
            found[key] = (label, [native])
        elif node and npm.is_absolute() and (npm / module).is_file():
            found[key] = (label, [node, str(npm / module)])
        elif key == "codex" and node:
            local = Path(os.environ.get("LOCALAPPDATA", "")) / "codex-cli" / "node_modules" / module
            if local.is_absolute() and local.is_file():
                found[key] = (label, [node, str(local)])
    return found


def arguments(key, writable=False, *, session=""):
    if session and (key != "dsh" or not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]{0,127}", session)):
        raise ValueError("Vivian 兼容模式（外部 CLI） 会话编号无效。")
    if key == "codex":
        mode = "workspace-write" if writable else "read-only"
        return ["exec", "--skip-git-repo-check", "--ephemeral", "--sandbox", mode, "-"]
    if key == "claude" and not writable:
        return ["-p", "--output-format", "text", "--tools", "", "--no-session-persistence"]
    if key == "dsh" and not writable:
        return ["headless", "--session-id", session, "-"] if session else ["headless", "-"]
    raise ValueError("不支持的权限组合。")


class ClientExit(ValueError):
    """保留外部进程退出码，不转存可能含敏感信息的标准错误。"""

    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


def execute(prefix, key, root, prompt, guard, writable=False, *, verbatim=False, session="", audit=None):
    """Check cancellation while waiting. Never interpret model output as a command."""
    env = {k: v for k, v in os.environ.items()
           if not k.upper().startswith(("FUSION_", "M9_", "VIVIAN_", "QT", "PYTHON", "_PYI_", "RAVEN_"))}
    root = plain(root)
    root.mkdir(parents=True, exist_ok=True)
    guard()
    args = arguments(key, writable, session=session)
    projected = audit and supported(prefix, key)
    if projected:
        args.insert(-1, "--json")
    with subprocess.Popen([*prefix, *args], cwd=plain(root), env=env,
                          stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                          creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)) as process:
        deadline = time.monotonic() + 300
        data = prompt.encode("utf8")
        try:
            if projected:
                output = collect(process, prompt, guard, deadline, audit)
            while not projected:
                guard()
                if time.monotonic() >= deadline:
                    raise TimeoutError("外部 Agent 超时。")
                try:
                    output, _ = process.communicate(data, timeout=0.4)
                    break
                except subprocess.TimeoutExpired:
                    data = None
            guard()
        finally:
            if process.poll() is None:
                if os.name == "nt":
                    subprocess.run([str(Path(os.environ["SystemRoot"]) / "System32/taskkill.exe"),
                                    "/T", "/F", "/PID", str(process.pid)], capture_output=True,
                                   creationflags=subprocess.CREATE_NO_WINDOW)
                if process.poll() is None:
                    process.kill()
    if process.returncode or not output.strip():
        if session:
            raise ClientExit(process.returncode, "未能继续 Vivian 兼容模式（外部 CLI） 会话，请检查编号、登录与权限。")
        raise ClientExit(process.returncode, "外部 Agent 未返回结果，请检查登录、模型及权限。")
    if verbatim:
        text = output.decode("utf8").removesuffix("\n").removesuffix("\r")
        if len(text) > 64000:
            raise ValueError("建议超过上限，请缩小选区。")
        return text
    return output.decode("utf8", "replace").strip()[:64000]


def turn(wb, key, prefix, job, request):
    """Run from the node's authorised agent directory, never from the installation."""
    from vivian_agent.workbench.adapters import note_input
    while not wb.notes.area_lock.acquire(timeout=.1):
        job.boundary()
    try:
        note = wb.notes.read(request["note_id"])
        meta = note["meta"]
        relative = directory(meta.get("agent_area", ""))
        scope = job.check()

        def guard():
            job.boundary()
            if scope != job.check() or not wb.zones.enforce(meta, "write_path", path=relative)["allowed"]:
                raise PermissionError()

        job.audit("context", directory=str(wb.workspace / relative), session=request.get("session", ""))
        try:
            answer = execute(prefix, key, wb.workspace / relative, note_input(note, request["prompt"]), guard,
                             session=request.get("session", ""), audit=job.audit)
        except (ValueError, TimeoutError, OSError) as exc:
            job.audit("error", error=str(exc) if type(exc) is ValueError else type(exc).__name__)
            raise
        job.emit("TextDelta", text=answer)
    finally:
        wb.notes.area_lock.release()


def install(wb):
    """Keep the embedded Harness as the default desktop agent."""
    wb.flows.adapters.pop("host", None)
    turns = wb.turns
    for key in list(turns.registry):
        if key != "vivian":
            turns.registry.pop(key)
    from native_app.room_step import linked, poll, run, ticket
    from native_app.graph_nodes import LocalNodes
    wb.local_nodes = LocalNodes(wb)
    wb.room_ticket = partial(ticket, wb)
    wb.room_poll = partial(poll, wb)
    wb.room_binding = partial(linked, wb)
    turns.register("hive-room", "蜂巢 · 等待复核", partial(run, wb))
    clients = discover()
    for key, (label, prefix) in clients.items():
        suffix = {"codex": "只读模式", "claude": "无工具", "dsh": "沿用本机配置"}[key]
        turns.register(key, label + " · " + suffix, partial(turn, wb, key, prefix))
        turns.transports[key] = "local-cli"
    return clients
