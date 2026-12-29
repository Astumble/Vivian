"""Graph bridge. Only the reviewed result crosses a room boundary."""
import json
import time

from vivian_agent.hive.service import Hive, identity


def linked(wb, key):
    config = wb.root / "studio.json"
    if not config.exists():
        return ""
    return json.loads(config.read_text("utf-8")).get("rooms", {}).get(key, "")


def ticket(wb, node: str, previous: str, token: str) -> dict:
    """桌面编排先冻结本轮任务范围。未关联时，房间号也由步骤键确定。"""
    meta = wb.notes.read_meta(node)
    if meta["kind"] not in ("hive", "discussion", "tasks"):
        raise ValueError("ROOM_REQUIRED")
    rid = linked(wb, node)
    request = "graph-" + token
    goal = meta["title"][:120]
    if rid:
        room = Hive(wb.root, stopped=wb.flows.stopped).call(rid, "human")
        tasks = list(room["tasks"])
        submit = room["mode"] == "divide" and not room["demo"] and (not tasks or bool(previous))
        goal = room["goal"][:120]
    else:
        tasks, submit = [], True
    if submit and len(previous) > 4000:
        raise ValueError("INPUT_TOO_LONG")
    room_id = rid or identity("", "human", request)
    task = identity(room_id, "human", request) if submit else ""
    return dict(room=room_id, bound=rid, request=request, title=goal, task=task,
                tasks=tasks, submitted=False, review="")


def poll(wb, node: str, previous: str, item: dict) -> str | None:
    """只复用原请求号，已确认提交的记录丢失或轮次变化时禁止补派。"""
    hive = Hive(wb.root, stopped=wb.flows.stopped)
    rid, request = item["room"], item["request"]
    if linked(wb, node) != item["bound"]:
        raise ValueError("ROOM_CHANGED")
    if not item["bound"] and not item["submitted"]:
        members = [dict(name=n, profile=n, provider="unbound") for n in ("执行", "复核")]
        hive.create(request, goal=item["title"], members=members)
    room = hive.call(rid, "human")
    if room["status"] == "paused":
        return None
    task = item["task"]
    expected = set(item["tasks"])
    if task:
        if not item["submitted"]:
            if set(room["tasks"]) - {task} != expected:
                raise ValueError("ROOM_CHANGED")
            room = hive.call(rid, "human", dict(op="add", title=item["title"], detail=previous), request)
        expected.add(task)
    if set(room["tasks"]) != expected or item["review"] and item["review"] != room["review"]:
        raise ValueError("ROOM_CHANGED")
    item.update(submitted=True, review=room["review"])
    if room["status"] != "completed":
        return None
    refs = [ref for t in room["tasks"].values() for ref in t.get("artifacts", [])]
    return json.dumps(dict(room=rid, cursor=room["seq"], summary=room["summary"], artifacts=refs,
                           review=room["review"], status="completed", unresolved=[]), ensure_ascii=False)


def run(wb, job, request):
    """Submit upstream context to a division room, then wait for the room review."""
    node = request["note_id"]
    rid = linked(wb, node)
    if not rid or wb.notes.read_meta(node)["kind"] not in ("hive","discussion","tasks"):
        raise ValueError("ROOM_REQUIRED")
    hive = Hive(wb.root, stopped=wb.flows.stopped)
    scope = job.check()
    room = hive.call(rid, "human")
    prompt = request["prompt"]
    upstream = prompt if prompt != "请执行本笔记的任务。" else ""
    if room["status"] == "paused":
        raise ValueError("ROOM_PAUSED")
    if room["mode"] == "divide" and not room["demo"] and (not room["tasks"] or upstream):
        if len(upstream) > 4000:
            raise ValueError("INPUT_TOO_LONG")
        room = hive.call(rid, "human", dict(op="add", title=room["goal"][:120], detail=upstream),
                         "graph-" + request["idempotency_key"])
    while True:
        job.boundary()
        if job.check() != scope or linked(wb, node) != rid:
            raise PermissionError()
        if room["status"] == "completed":
            refs = [ref for task in room["tasks"].values() for ref in task.get("artifacts", [])]
            result = dict(room=rid, cursor=room["seq"], summary=room["summary"], artifacts=refs)
            job.emit("TextDelta", text=json.dumps(result, ensure_ascii=False))
            return
        time.sleep(.45)
        room = hive.call(rid, "human")
