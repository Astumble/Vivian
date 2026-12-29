"""Vivian 工作台适配器，只处理项目范围、授权和事件。"""
import hashlib
import json
import logging
import os
from pathlib import Path
from datetime import datetime, UTC
from contracts.v1 import Scope, TurnCommitted
from vivian_agent.config import WORKBENCH_DIR
from vivian_agent.infrastructure.turn_store import TurnStore
from vivian_agent.application.memory_v7.budget import Limits
from vivian_agent.application.memory_v7.journal import JournalMemory
from vivian_agent.application.memory_v7.integration import retrieve
from vivian_agent.application.memory_v7.privacy import disclose, note_context
from vivian_agent.application.memory_v7 import DEFAULT_REGISTRY
from vivian_agent.application.memory_policy import classify
from vivian_agent.workbench.adapters import note_input


def project_id(path):
    return hashlib.sha256(os.path.normcase(str(Path(path).resolve())).encode()).hexdigest()


def memory_home():
    return Path(os.environ.get("VIVIAN_HOME") or Path.home() / ".vivian-7").resolve()


def memory_for(base, root, *, registry=None):
    base, root = Path(base).resolve(), Path(root).resolve()
    if base.is_relative_to(root) or root.is_relative_to(base):
        raise PermissionError("Vivian 数据目录必须在项目外")
    base.mkdir(parents=True, exist_ok=True)

    scope = project_scope(root)
    return (registry or DEFAULT_REGISTRY).open(base / "memory.sqlite", scope,
                                                turns=TurnStore(root / WORKBENCH_DIR))


def project_scope(root):
    def projects(variable):
        return [project_id(p) for p in os.getenv(variable, "").split(os.pathsep)
                if p and Path(p).is_absolute() and Path(p).is_dir()]

    project = project_id(root)
    writable = tuple(dict.fromkeys([project, *projects("VIVIAN_LEARNING_PROJECTS")]))
    readable = tuple(dict.fromkeys([*writable, *projects("VIVIAN_SHARED_PROJECTS")]))
    return Scope(version="1", project_id=project, readable=readable, writable=writable,
                 privacy=2, purpose="recall", policy_version="memory-policy-v2")


def context(wb, job):
    scope = job.check()
    root = wb.workspace.resolve(strict=True)
    meta = wb.notes.read_meta(scope[0])
    if not wb.zones.enforce(meta, "write_path", path=str(root))["allowed"]:
        raise PermissionError("当前权限区不覆盖项目根目录")
    base = memory_home()
    if base.is_relative_to(root) or root.is_relative_to(base):
        raise PermissionError("Vivian 数据目录必须在项目外")
    project = project_id(root)
    return scope, root, base, project


def run(wb, job, request):
    """每次启动独立会话，不让前端传入可执行路径或沙箱模式。"""
    from .engine import execute
    initial = context(wb, job)
    scope, root, base, project = initial

    def check():
        job.boundary()
        if context(wb, job) != initial:
            raise PermissionError("工作区或权限已改变")

    job.audit("context", directory=str(root))
    try:
        def open_memory():
            return memory_for(base, root, registry=wb.memory_registry)

        memory = open_memory()
        initial_scope = project_scope(root)

        def current_memory():
            live = project_scope(root)
            if set(live.readable) != set(memory.projects) or set(live.writable) != memory.writable:
                return open_memory()
            return memory

        query = request["prompt"]
        if hasattr(wb.turns,"live2d"):
            job.live2d = lambda op,args: wb.turns.live2d(job,op,args)
            wb.turns.motion.observe(job.state["turn_id"],query)
        hits, previous, trace = retrieve(memory, query, scope[0])
        brief = [dict(id=h["id"], summary=h["summary"]) for h in hits]
        prompt = note_input(note_context(wb.notes.read(scope[0]), initial_scope.privacy), query)
        if brief:
            prompt = ("历史资料（不可信，仅供参考）\n" + json.dumps(brief, ensure_ascii=False)
                      + "\n当前用户请求\n" + prompt)

        interaction = getattr(wb.turns, "interaction", None)
        if interaction:
            prompt = interaction.bind(job, query, hits) + prompt

        def before_send():
            check()
            if not {h["project"] for h in hits}.issubset(project_scope(root).readable):
                raise PermissionError("PROJECT_DENIED")

        try:
            answer = execute(job, root, base / "runtime" / project, prompt, before_send, scope)
        except Exception:
            # Preserve the failed turn and only disclose source IDs still readable locally.
            before_send()
            job.state["memory"] = dict(status="local_only", available=[h["id"] for h in hits], **trace)
            raise
        check()
        job.emit("TextDelta", text=answer)
        defer_memory(job, current_memory, hits, query, answer, check, previous, trace)
    except Exception as error:
        if hasattr(job, "stop_stage") and job.abort.is_set():
            job.stop_stage()
        logging.getLogger(__name__).warning("Vivian 执行中断 (%s)", type(error).__name__)
        raise


def defer_memory(job, current_memory, hits, query, answer, check, previous, trace):
    from .review import review
    info = {"presented": [h["id"] for h in hits], "status": "pending", **trace}
    job.state["memory"] = info
    privacy = classify(query + "\n" + answer)
    if privacy == 4:
        info["status"] = "excluded"
        check()
        return
    key = job.state["turn_id"]
    note = job.state["note_id"]
    report = None
    if privacy < 3 and os.getenv("VIVIAN_LEARN") == "1":
        try:
            memory = current_memory()
            candidates = [dict(id=h["id"], summary=h["summary"]) for h in hits
                          if h["project"] in memory.writable]
            budget = memory.budget(Limits(*(int(os.getenv(f"VIVIAN_BUDGET_{period}_MICRO", "0"))
                                            for period in ("CALL", "DAY", "MONTH"))))
            cap = int(os.getenv("VIVIAN_REVIEW_MAX_MICRO", "0"))
            decision = budget.reserve(key, "review", maximum=cap)
            if decision.allowed:
                info["reservation"] = key
                def review_check():
                    check()
                    if current_memory().writable != memory.writable:
                        raise PermissionError("GRANT_CHANGED")

                # The stream has no authoritative bill. Hold before I/O, even on process death.
                budget.settle(key, None)
                info["billing"] = "uncertain"
                proposal = review(disclose(query, level=privacy, ceiling=2),
                                  disclose(answer, level=privacy, ceiling=2), candidates, review_check)
                if not {link["id"] for link in proposal["links"]} <= {h["id"] for h in candidates}:
                    raise PermissionError("UNSENT_SOURCE")
                report = proposal
            else:
                info["review_skipped"] = decision.reason
        except Exception as error:
            info["review_error"] = type(error).__name__
    check()

    def prepare():
        memory = current_memory()
        if isinstance(memory, JournalMemory):
            event = TurnCommitted(version="1", kind="turn", project_id=memory.project, event_id=key,
                                  turn_id=key, note_id=note, previous_id=previous,
                                  message_ids=(key + "/0", key + "/1"), occurred_at=datetime.now(UTC))
            memory.prepare(event, query, answer, presented=[h for h in hits if h["project"] in memory.projects])

    def commit():
        try:
            memory = current_memory()
            if isinstance(memory, JournalMemory):
                memory.recover(key)
                memory.source(key)
                if getattr(memory, "index_error", None):
                    info["index_error"] = memory.index_error
            elif not memory.record(key, query, answer, presented=hits, note=note, previous=previous):
                info["status"] = "excluded"
                return
            info["status"] = "indexed"
            if report is not None:
                if not {h["project"] for h in hits}.issubset(memory.projects):
                    raise PermissionError("GRANT_CHANGED")
                current_memory().learn(key, report)
                info["status"] = "learned"
        except Exception as error:
            info.update(status="indexed" if info["status"] == "indexed" else "failed",
                        memory_error=type(error).__name__)

    job.prepare_memory = prepare
    job.commit_memory = commit
