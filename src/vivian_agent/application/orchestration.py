"""Translate a validated note graph into LangGraph. Only the host invokes agents."""
from functools import partial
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
        if bool(step["contains"]) != bool(step["match"]) or (step["contains"] and not step["contains"].strip()) or (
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


def build(plan, run):
    from langgraph.checkpoint.memory import InMemorySaver
    from langgraph.graph import END, START, StateGraph
    from langgraph.types import interrupt

    graph = StateGraph(State)
    names = {key: f"step_{i}" for i, key in enumerate(plan["steps"])}
    entry = {key: ("review_" + names[key] if row["review"] or row["agent"] != "stub"
                   else names[key]) for key, row in plan["steps"].items()}

    def review(key, state):
        interrupt({"note": key})
        return {"target": key}

    def execute(key, state):
        step = plan["steps"][key]
        output = run.execute(key, state["output"])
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
    return graph.compile(checkpointer=InMemorySaver())


def drive(plan, run):
    """Separate the checkpoint from any model invocation or workbench writes."""
    from langgraph.types import Command
    from langsmith import tracing_context

    with tracing_context(enabled=False):
        graph = build(plan, run)
        config = {"configurable": {"thread_id": run.id}, "recursion_limit": 2 * plan["limit"] + 4}
        result = graph.invoke({"output": "", "target": plan["entry"]}, config)
        while result.get("__interrupt__"):
            note = result["__interrupt__"][0].value["note"]
            run.review(note, result.get("output", ""))
            result = graph.invoke(Command(resume=True), config)
