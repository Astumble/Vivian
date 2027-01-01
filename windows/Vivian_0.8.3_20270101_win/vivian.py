"""Vivian 开发版。默认只走标准输入输出，旧工作台由 --workbench 显式载入。"""
import argparse
import json
import os
from pathlib import Path
import sys
from uuid import uuid4

ROOT = Path(__file__).resolve().parent
sys.path[:0] = [str(ROOT / item) for item in (".", "app/src", "app", "harness/python/sdk/src")]


def dispatch(wb, memory, request):
    from vivian_agent.application.memory_v7.integration import RehearsalMemory
    op = request["op"]
    if op == "catalog":
        from vivian_agent import __version__
        from vivian_agent.extensions.agents.review import chat_key
        from vivian_agent.application.memory_v7 import DEFAULT_REGISTRY
        registry = wb.memory_registry or DEFAULT_REGISTRY
        status = memory.lab.status() if isinstance(memory, RehearsalMemory) else None
        return dict(agent="vivian", version=__version__, memory_contract="1", modules=list(registry.names),
                    workspace=str(wb.workspace), project=memory.project, memory_engine=status["mode"] if status else memory.engine,
                    configured=bool(chat_key()), learn=os.getenv("VIVIAN_LEARN") == "1",
                    notes=wb.notes.list_notes(), **({"rehearsal": status} if status else {}))
    if op == "note":
        return wb.create_note(dict(kind="chat", title=request.get("title", "Vivian")))
    if op == "start":
        prompt = request["prompt"]
        if not isinstance(prompt, str) or not prompt.strip():
            raise ValueError("invalid input")
        return wb.turns.start(dict(agent="vivian", prompt=prompt, note_id=request["note_id"],
                                   confirm=request.get("confirm") is True,
                                   idempotency_key=request.get("idempotency_key") or str(uuid4())))
    if op in {"status", "approve", "cancel"}:
        key = request["turn_id"]
        if op != "status":
            runtime = wb.turns.active(key)
            if runtime is None:
                raise KeyError(key)
            if op == "approve":
                runtime.approve(key, request["tool_call_id"], request["decision"])
            else:
                runtime.cancel(key)
        return wb.turns.snapshot(key)
    if op == "recall":
        from vivian_agent.application.memory_v7.integration import retrieve
        hits, _, trace = retrieve(memory, request["query"], "")
        return dict(hits=hits, **trace)
    if op == "search":
        return memory.search(request["query"])
    if op == "segments":
        return [ref.model_dump(mode="json") for ref in memory.segments.split(
            request["id"], request.get("message", 1), missed=request.get("missed") is True)]
    if op == "vector_status":
        if isinstance(memory, RehearsalMemory):
            return memory.lab.status()["index"]
        current = memory.vectors.active()
        return current.model_dump(mode="json") if current else None
    if op == "evidence":
        return memory.evidence.replay(request["id"])
    if op == "facts":
        return [dict(r, evidence=r["evidence"].model_dump(mode="json"))
                for r in memory.facts.resolve(request["name"], at=request.get("at"))]
    if op == "neighbors":
        return memory.history.neighbors(request["id"])
    if op == "job_status":
        return memory.scheduler.status(request["id"])
    if op == "probe":
        return memory.probe(request["query"], request.get("k", 5), request.get("leaves", 2))
    if op == "experiment":
        return memory.experiment(request.get("profile", "quality"))
    if op == "activate":
        return memory.activate(request["report"], request["engine"], confirm=request.get("confirm"))
    if op == "rollback":
        if isinstance(memory, RehearsalMemory):
            return memory.rollback(confirm=request.get("confirm"), revision=request.get("revision"))
        return memory.rollback(confirm=request.get("confirm"))
    if op == "rebuild" and request.get("confirm") is True:
        return memory.rebuild()
    if op == "feedback" and request.get("confirm") is True:
        return memory.feedback(request["id"], request["positive"], request["negative"], source="user")
    if op == "retract" and request.get("confirm") is True:
        memory.retract(request["event"])
        return {"retracted": request["event"]}
    if op == "classify" and request.get("confirm") is True:
        memory.classify(request["id"], kind=request["kind"], fact=request.get("fact"),
                        confirmed=request.get("confirmed", False))
        return {"classified": request["id"]}
    if op in {"source", "inspect", "space"}:
        return getattr(memory, op)(request["id"])
    if op == "undo" and request.get("confirm") is True:
        memory.undo(request["id"])
        return {"undone": request["id"]}
    raise ValueError("unknown command")


def stdio(root, base, *, memory_registry=None):
    from vivian_agent.bootstrap.workspace import close_workbench
    from vivian_agent.extensions.agents.vivian import memory_for
    from vivian_agent.workbench.api import WorkbenchService
    wb = WorkbenchService(root, memory_registry=memory_registry)
    try:
        memory = memory_for(base, root, registry=wb.memory_registry)
        for line in sys.stdin:
            try:
                reply = dict(ok=True, data=dispatch(wb, memory, json.loads(line)))
            except Exception as error:
                reply = dict(ok=False, error=type(error).__name__)
                if isinstance(error, ValueError) and str(error).isupper() and str(error).isidentifier():
                    reply["code"] = str(error)
            print(json.dumps(reply, ensure_ascii=False), flush=True)
    finally:
        close_workbench(wb)


def workbench(root, port, *, memory_registry=None):
    from http.server import ThreadingHTTPServer
    from vivian_agent.ui.shell import _Handler
    from vivian_agent.bootstrap.workspace import close_workbench
    from vivian_agent.service import LocalService

    service = LocalService(root, memory_registry=memory_registry)
    handler = type("VivianWorkbench", (_Handler,), {"service": service})
    try:
        with ThreadingHTTPServer(("127.0.0.1", port), handler) as server:
            print(f"Vivian  http://127.0.0.1:{server.server_port}/", flush=True)
            server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        close_workbench(service.workbench)


def main():
    parser = argparse.ArgumentParser(description="Vivian 工程助手 · 本地后端")
    parser.add_argument("--workspace", type=Path, required=True, help="要打开的项目目录")
    parser.add_argument("--workbench", action="store_true", help="同时提供原版浏览器工作台")
    parser.add_argument("--port", type=int, default=0)
    parser.add_argument("--rehearsal", action="store_true", help="仅使用已初始化的 V27 本机演练库")
    parser.add_argument("--configured", action="store_true", help="使用本机 BGE 和记在虚拟环境里的 DeepSeek 对话密钥")
    options = parser.parse_args()
    root = options.workspace.resolve(strict=True)
    from vivian_agent.extensions.agents.vivian import memory_home
    base = memory_home()
    if not root.is_dir() or base.is_relative_to(root) or root.is_relative_to(base) or root == Path(root.anchor):
        parser.error("请指定独立项目目录，和 Vivian 数据目录分开")
    registry = None
    if options.configured and options.rehearsal:
        parser.error("模拟批准与真实模型配置互斥")
    if options.configured:
        area = Path(os.getenv("LOCALAPPDATA") or Path.home()) / "VivianAgent" / "0.8"
        os.environ.setdefault("VIVIAN_HOME", str(area / "data"))
        base = memory_home()
        if base.is_relative_to(root) or root.is_relative_to(base):
            parser.error("工作区与数据目录必须分开")
        from desktop import registry as configured_registry
        registry = configured_registry()
    if options.rehearsal:
        from urllib.parse import urlsplit
        from vivian_agent.application.memory_v7.integration import rehearsal_registry
        from vivian_agent.extensions.agents.vivian import project_id
        from vivian_agent.extensions.agents.review import endpoint
        if not os.getenv("VIVIAN_HOME") or (os.getenv("VIVIAN_API_KEY") and
                urlsplit(endpoint()).hostname not in {"127.0.0.1", "::1"}):
            parser.error("演练需要专用数据目录，模型仅限本机回环")
        registry = rehearsal_registry(base / "memory.sqlite", project_id(root))
    from native_app.inspector_feed import install
    install()
    if options.workbench:
        workbench(root, options.port, memory_registry=registry)
    else:
        stdio(root, base, memory_registry=registry)


if __name__ == "__main__":
    main()
