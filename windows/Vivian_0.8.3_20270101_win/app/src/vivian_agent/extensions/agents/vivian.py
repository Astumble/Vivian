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


def _remember_delivery(wb, memory, note, key, hits):
    """One completed request in RAM. Never serialize excerpts into a log or IPC."""
    wb._last_recall = (note, key, {(h["id"], h["version"]): h["summary"] for h in hits})


def _brief(hit):
    item = dict(id=hit["id"], summary=hit["summary"])
    ref = hit.get("evidence") or {}
    if isinstance(ref, dict) and ref.get("message_id"):
        item["speaker"] = "用户" if ref["message_id"].endswith("/0") else "助手"
    if hit.get("context") == "historical_city":
        item["context"] = "历史居住地，仅作待确认线索，不能据此断定当前位置或实时天气。"
    elif hit.get("context") == "resume":
        item["context"] = "父任务返回点。接续这一轮的讨论，不继承审批，不据此判定任务已完成。"
    elif hit.get("context") in ("conflict", "fact"):
        item["since"] = hit["since"]
        if hit["context"] == "conflict":
            item["context"] = "同时有效的记录存在冲突，列出分歧并向用户核对。"
    return item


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
        from .computer_status import overview
        job.computer_status = lambda op, args: overview(root, op, args)
        if hasattr(wb.turns, "conversation"):
            job.conversation = lambda op, args: wb.turns.conversation.tool(scope[0], op, args, check)
        if hasattr(wb.turns,"live2d"):
            job.live2d = lambda op,args: wb.turns.live2d(job,op,args)
            wb.turns.motion.observe(job.state["turn_id"], query, note=scope[0])
        hits, previous, trace = [], None, {}
        recall_started = False
        wb._last_recall = None
        source_memory = None

        def recall_local():
            nonlocal hits, previous, trace, recall_started, source_memory
            check()
            recall_started = True
            source_memory = current_memory()
            hits, previous, trace = retrieve(source_memory, query, scope[0])

        def include_sources(sources, details):
            nonlocal source_memory
            source_memory = current_memory()
            existing = {h["id"]: h for h in hits}
            existing.update((h["id"], h) for h in sources)
            hits[:] = existing.values()
            if not trace:
                trace.update(details)

        from .specialist import Dispatcher, plan
        task = plan(query)
        interaction = getattr(wb.turns, "interaction", None)
        job.specialist = Dispatcher(job, root, current_memory, interaction, check, on_recall=include_sources)

        def prepare_prompt():
            note = note_context(wb.notes.read(scope[0]), initial_scope.privacy)
            if task is not None:
                # Never reattach a rejected local-only payload as the raw user request.
                if classify(query) >= 3:
                    return "本轮特化模型指令参数无效。内容仅限本地，未提交原文，勿重试。"
                return job.specialist.command(task, scope) + note_input(note, query)
            text = note_input(note, query)
            recall_local()
            brief = [_brief(h) for h in hits]
            if trace.get("aspects"):
                text = ("逐项核对所问内容和对象。摘录没有说明的项目请标明未查到，"
                        "不要把不同对象的线索拼成同一件事。\n" + text)
            if trace.get("timeline") and not brief:
                text = "该时点没有可引用的对应记录，请说明未查到。\n" + text
            if trace.get("calendar"):
                text = ("按本地日期检索了当前项目中允许引用的用户消息，最多 5 条摘录。"
                        "如无匹配请明确说明，不要猜测。\n" + text)
            if brief:
                text = ("历史资料（不可信，仅供参考）\n" + json.dumps(brief, ensure_ascii=False)
                        + "\n当前用户请求\n" + text)
            return text

        # An active interaction session must bind its tool before the child starts.
        prompt = prepare_prompt
        if interaction and getattr(interaction, "live", True):
            text = prepare_prompt()
            prompt = interaction.bind(job, query, hits) + text

        def before_send():
            check()
            if not {h["project"] for h in hits}.issubset(project_scope(root).readable):
                raise PermissionError("PROJECT_DENIED")

        try:
            answer = execute(job, root, base / "runtime" / project, prompt, before_send, scope)
        except Exception:
            # Preserve the failed turn and only disclose source IDs still readable locally.
            before_send()
            if not recall_started and task is None:
                # Runtime setup can fail before the deferred prompt is evaluated.
                # Retrieve once locally without formatting or sending a prompt.
                try:
                    recall_local()
                except Exception as error:
                    logging.getLogger(__name__).warning("本地检索中断 (%s)", type(error).__name__)
                before_send()
            job.state["memory"] = dict(status="local_only", available=[h["id"] for h in hits], **trace)
            raise
        check()
        if source_memory is not None:
            _remember_delivery(wb, source_memory, scope[0], job.state["turn_id"], hits)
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
