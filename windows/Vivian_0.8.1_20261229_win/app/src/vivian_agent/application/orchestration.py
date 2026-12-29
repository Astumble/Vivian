"""Translate a validated note graph into LangGraph. Only the host invokes agents."""
from functools import partial
import json
import re
from typing import TypedDict


class State(TypedDict):
    output: str
    target: str


def reachable(plan, targets):
    """Check directed edges, collect only reachable cards and detect back edges."""
    active: set[str] = set()
    visited: set[str] = set()
    cyclic = False

    def visit(key):
        nonlocal cyclic
        if key in active:
            cyclic = True
            return
        if key in visited:
            return
        if key not in targets or key not in plan["steps"]:
            raise ValueError("NOTE_NOT_FOUND")
        visited.add(key)
        active.add(key)
        step = plan["steps"][key]
        if "session" in step and (step["agent"] != "dsh" or not isinstance(step["session"], str)
                                  or not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]{0,127}", step["session"])):
            raise ValueError("INVALID_ARGUMENT")
        if step["agent"] == "python-script":
            retries = step.get("retries", 0)
            if (not step.get("file") or step["contains"] or type(retries) is not int or not 0 <= retries <= 3
                    or bool(retries) != bool(step["match"]) or step["match"] and step["match"] == step["next"]
                    or step.get("parallel", "").casefold() == step["file"].casefold()):
                raise ValueError("INVALID_ARGUMENT")
        elif set(step) & {"retries", "file", "parallel", "source"}:
            raise ValueError("INVALID_ARGUMENT")
        elif bool(step["contains"]) != bool(step["match"]) or (step["contains"] and not step["contains"].strip()) or (
                step["match"] and step["next"] == step["match"]):
            raise ValueError("INVALID_ARGUMENT")
        for dst in (step["next"], step["match"]):
            if dst:
                if dst not in targets[key]:
                    raise ValueError("FLOW_REFUSED")
                visit(dst)
        active.remove(key)

    visit(plan["entry"])
    if visited != set(plan["steps"]):
        raise ValueError("INVALID_ARGUMENT")
    return cyclic


def build(plan, run, saver):
    """按宿主冻结的节点顺序编译，恢复时仍使用同一份定义。"""
    from langgraph.graph import END, START, StateGraph
    from langgraph.types import interrupt

    graph = StateGraph(State)
    names = {key: f"step_{i}" for i, key in enumerate(plan["steps"])}
    entry = {key: ("review_" + names[key] if row["review"] or row["agent"] not in ("stub", "note-input")
                   else names[key]) for key, row in plan["steps"].items()}

    def review(key, state):
        interrupt({"note": key})
        return {"target": key}

    def execute(key, state):
        step = plan["steps"][key]
        output = run.execute(key, state["output"])
        if step["agent"] == "python-script":
            result = json.loads(output)
            matched = result["ok"] is False
            if matched and not run.can_retry(key, step.get("retries", 0)):
                run.reject(key, output, result["reason"])
        else:
            matched = bool(step["match"] and step["contains"] in output)
        target = step["match"] if matched else step["next"]
        run.record(key, target, matched, output)
        return {"target": target, "output": output}

    def route(state):
        return entry[state["target"]] if state["target"] else END

    graph.add_edge(START, entry[plan["entry"]])
    for key, step in plan["steps"].items():
        name = names[key]
        if name != entry[key]:
            graph.add_node(entry[key], partial(review, key))
            graph.add_edge(entry[key], name)
        graph.add_node(name, partial(execute, key))
        if step["match"]:
            graph.add_conditional_edges(name, route, [entry[step["match"]], entry.get(step["next"], END)])
        else:
            graph.add_edge(name, entry.get(step["next"], END))
    return graph.compile(checkpointer=saver)


def drive(plan, run, saver, resume: str | None = None) -> str | None:
    """在下一处中断返回控制权。恢复前确保审批对应同一个节点和上游结果。"""
    from langgraph.types import Command
    from langsmith import tracing_context

    with tracing_context(enabled=False):
        graph = build(plan, run, saver)
        config = {"configurable": {"thread_id": run.id}, "recursion_limit": 2 * plan["limit"] + 4}
        if resume is not None:
            saved = graph.get_state(config)
            if (len(saved.interrupts) != 1 or saved.interrupts[0].value != {"note": resume}
                    or saved.values.get("output") != run.snapshot()["output"]):
                raise ValueError("REQUEST_CONFLICT")
            # 在已验证的审批检查点外等候蜂巢，不占用模型回合或驻留线程。
            if plan["steps"][resume]["agent"] == "hive-room" and not run.room_ready(resume):
                return resume
            result = graph.invoke(Command(resume=True), config, durability="sync")
        else:
            result = graph.invoke({"output": "", "target": plan["entry"]}, config, durability="sync")
        if result.get("__interrupt__"):
            return result["__interrupt__"][0].value["note"]
        return None
