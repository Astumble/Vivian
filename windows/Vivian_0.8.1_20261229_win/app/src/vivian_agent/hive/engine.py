"""房间状态机。对去重、有序事件应用相同领域规则，可重建任务板和失效的复核。"""
from copy import deepcopy
from typing import Any

from .rules import create, require, team, text
from .tasks import add, mutate, schedule

Row = dict[str, Any]
TEAM = ("invite", "approve", "reject", "policy", "bind")
TASK = ("add", "take", "step", "done", "drop", "ask", "answer", "assign", "decline")


def visible(msg: Row, actor: str) -> bool:
    """定向消息仅收发双方可读。公开 @ 不限制其他成员阅读。"""
    return msg["to"] == "*" or actor in (msg["to"], msg["actor"])


def send(room: Row, actor: str, data: Row, event: Row) -> None:
    """回复继承原有阅读边界，同一根问题最多派生二十次。"""
    kind = data.get("kind", "message")
    require(kind in ("message", "question", "answer", "withdraw"))
    target = data.get("to", "*")
    mentions = data.get("mentions", [])
    require(target == "*" or target in room["cursors"])
    require(isinstance(mentions, list) and all(s in room["cursors"] for s in mentions))
    task = data.get("task", "")
    require(not task or task in room["tasks"])
    parent_id = text(data, "reply_to", 64, False)
    messages = room["messages"]
    parent = next((m for m in messages if m["id"] == parent_id and visible(m, actor)), None)
    require(not parent_id or parent)
    root = event["id"]
    if kind in ("answer", "withdraw"):
        if not parent or parent["kind"] != "question" or not parent["open"]:
            raise ValueError("INVALID_ARGUMENT")
        require((actor == parent["actor"]) == (kind == "withdraw"), "PERMISSION_DENIED")
    if parent:
        if parent["to"] != "*":
            target = parent["to"] if actor == parent["actor"] else parent["actor"]
        if kind in ("answer", "withdraw"):
            parent["open"] = False
        root = parent["root"]
        if kind == "question":
            require(sum(m["root"] == root and m["kind"] == "question" for m in messages) < 21,
                    "REQUEST_CONFLICT")
    body = text(data, "content", 12000, kind != "withdraw")
    if room["mode"] == "blind" and not room["review"] and actor != "human":
        raise ValueError("PERMISSION_DENIED")
    wake = ([target] if target != "*" else list(room["seats"]) if actor == "human" else mentions)
    messages.append(dict(id=event["id"], seq=event["seq"], at=event["at"], actor=actor, to=target,
                         mentions=mentions if target == "*" else [], task=task, kind=kind, content=body,
                         reply_to=parent_id, root=root, open=kind == "question",
                         wake=[s for s in wake if s != actor]))


def control(room: Row, op: str, at: int) -> None:
    """暂停时冻结邀请期限，不把用户离开时间计入超时。"""
    if op == "pause":
        require(room["status"] != "paused")
        room.update(previous=room["status"], status="paused", paused_at=at)
    else:
        require(room["status"] == "paused")
        for t in room["tasks"].values():
            if t["offer"]:
                t["offer"]["due"] += max(0, at - room["paused_at"])
        room.update(status=room.pop("previous"), turns=0, paused_at=0)


def dispatch(room: Row, e: Row) -> None:
    """人和 Agent 共享同一套事件入口。调度事件只能由宿主生成。"""
    actor, eid, data = e["actor"], e["id"], e["data"]
    op = data["op"]
    human = actor == "human"
    if op == "tick":
        require(actor == "host", "PERMISSION_DENIED")
        return
    require(actor in room["cursors"], "PERMISSION_DENIED")
    if op == "cursor":
        seq = data.get("cursor")
        require(type(seq) is int and 0 <= seq <= room["seq"])
        room["cursors"][actor] = max(seq, room["cursors"][actor])
        return
    if not human:
        require(room["seats"][actor]["level"] >= 1, "PERMISSION_DENIED")
    if op in ("pause", "resume"):
        require(human and room["status"] != "completed", "PERMISSION_DENIED")
        control(room, op, e["at"])
        return
    if room["status"] == "paused" and human and op == "send":
        control(room, "resume", e["at"])
    require(room["status"] != "paused", "REQUEST_CONFLICT")
    require(room["status"] != "completed" or (human and op == "add"), "REQUEST_CONFLICT")
    if op in TEAM:
        team(room, actor, data, eid)
    elif op in TASK:
        if op == "add" and room["review"]:
            room.update(review="", reviewer="", summary="", status="running")
        mutate(room, actor, data, eid)
        if op == "take":
            room["tasks"][data["task"]]["claimed_at"] = e["at"]
        if op in ("take", "step", "ask", "answer", "done"):
            room["tasks"][data["task"]]["updated_at"] = e["at"]
    elif op == "review":
        require(room["status"] == "review" and data.get("base") == room["review"], "REQUEST_CONFLICT")
        require(room["reviewer"] == actor, "PERMISSION_DENIED")
        room.update(status="completed", summary=text(data, "content"))
    elif op == "send":
        send(room, actor, data, e)
    else:
        raise ValueError("INVALID_ARGUMENT")
    if human:
        room["turns"] = 0
    elif op in ("send", "invite"):
        room["turns"] += 1
        if room["turns"] >= 60:
            control(room, "pause", e["at"])


def apply(state: Row, e: Row) -> Row:
    """先在副本校验事件，失败不得污染原投影。"""
    data = e["data"]
    if not state:
        require(e["actor"] == "human" and data["op"] == "create", "PERMISSION_DENIED")
        room = create(data, e["id"])
        if room["mode"] == "blind":
            for s in room["seats"]:
                add(room, dict(title=room["goal"][:120], target=s), e["id"] + s)
    else:
        room = deepcopy(state)
        dispatch(room, e)
    if data["op"] != "cursor":
        schedule(room, e["at"], e["id"])
    room.update(revision=e["id"], seq=e["seq"])
    return room


def ordering(e: Row) -> tuple:
    """同一逻辑序号上人工改派优先，其余按身份及事件 ID 稳定排序。"""
    rank = 0 if e["actor"] == "human" and e["data"]["op"] == "assign" else 1
    return e["seq"], rank, e["actor"], e["id"]


def replay(events: list[Row]) -> Row:
    """单机日志已有全序。相同记录乱序、重复投递时按逻辑序号重放。"""
    seen: dict[str, Row] = {}
    state: Row = {}
    for e in sorted(events, key=ordering):
        if e["id"] in seen:
            require(e == seen[e["id"]], "REQUEST_CONFLICT")
            continue
        seen[e["id"]] = e
        try:
            state = apply(state, e)
        except ValueError as exc:
            if not state or str(exc) != "REQUEST_CONFLICT":
                raise
            state["conflicts"].append(e["id"])
            state["seq"] = e["seq"]
    return state


def view(room: Row, actor: str, cursor: int = 0) -> Row:
    """统一过滤可见性，避免通过任务详情、私信回复或席位信息泄漏答案。"""
    require(actor in room["cursors"], "PERMISSION_DENIED")
    data = {k: deepcopy(room[k]) for k in ("id", "goal", "mode", "status", "policy", "seats", "tasks",
            "review", "reviewer", "summary", "seq", "demo", "revision", "turns", "parallel")}
    for member in data["seats"].values():
        member.pop("credential")
    if actor == "human":
        data["requests"] = deepcopy(room["requests"])
    data["candidates"] = {k: item["name"] for k, item in room["candidates"].items()
                          if not any(s["profile"] == k for s in room["seats"].values())}
    if room["mode"] == "blind" and not room["review"]:
        for task in data["tasks"].values():
            if task["target"] != actor:
                for key in ("steps", "result", "artifacts", "answer", "question"):
                    task.pop(key)
                if actor == "human" and task["state"] == "asking":
                    task["question"] = room["tasks"][task["id"]]["question"]
    messages = [m for m in room["messages"] if visible(m, actor)]
    data["messages"] = [m for m in messages if m["seq"] > cursor]
    data["unread"] = sum(m["actor"] != actor and m["seq"] > room["cursors"][actor] for m in messages)
    return data
