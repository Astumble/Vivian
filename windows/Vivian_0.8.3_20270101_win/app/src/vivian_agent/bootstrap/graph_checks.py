"""启动前和运行时使用同一套节点与连线检查。检查不消耗请求号。"""
from vivian_agent.application.orchestration import reachable
from vivian_agent.workbench.graph import outgoing


def destinations(wb):
    edges = wb.edges.list()
    return {note["id"]: {edge["to"] for edge in outgoing(edges, note["id"], auto_only=False)}
            for note in wb.notes.list_notes()}


def check_plan(turns, plan, starting, *, collect=False):
    wb = turns.wb
    cyclic = reachable(plan, destinations(wb))
    agents = {item["id"] for item in turns.catalog() if item["cancel"]} | {"stub"}
    local = getattr(wb, "local_nodes", None)
    checks = []
    for key, step in plan["steps"].items():
        row = dict(node=key, error="", warning="", directory="")
        try:
            turns.guard({"note_id": key})
            if not (local and local.validate(key, step, starting)) and step["agent"] not in agents:
                raise ValueError("AGENT_NOT_FOUND")
            if starting and local:
                local.check_dependencies(key, step, row)
        except (ValueError, OSError) as error:
            if not collect:
                raise
            code = str(error)
            row["error"] = code if code in {
                "PERMISSION_DENIED", "AGENT_NOT_FOUND", "INVALID_ARGUMENT", "SCRIPT_FILE", "SCRIPT_INPUT",
                "ROOM_MISSING", "ROOM_PAUSED", "OUTPUT_DENIED", "DIRECTORY_INVALID",
            } else "INVALID_ARGUMENT"
        checks.append(row)
    return dict(cyclic=cyclic, checks=checks)
