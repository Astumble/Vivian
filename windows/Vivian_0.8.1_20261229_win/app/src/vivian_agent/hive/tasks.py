"""蜂巢领域层。任务变更以版本为前置条件，邀请、回收及复核均不调用模型。"""
from typing import Any

from .rules import require, text

Row = dict[str, Any]


def ready(room: Row, task: Row) -> bool:
    """所有依赖都只引用已有任务，从创建顺序杜绝环。"""
    return all(room["tasks"][key]["state"] == "done" for key in task["deps"])


def add(room: Row, data: Row, key: str) -> None:
    """按事件编号建立任务，禁止越过依赖或指派不存在的席位。"""
    tasks = room["tasks"]
    deps = data.get("deps", [])
    target = data.get("target", "")
    require(isinstance(deps, list) and all(isinstance(x, str) and x in tasks for x in deps))
    require(len(tasks) < 128 and len(deps) == len(set(deps)) and (not target or target in room["seats"]))
    tasks[key] = dict(id=key, title=text(data, "title", 120), detail=text(data, "detail", 4000, False),
                      deps=deps, target=target, state="open", rev=key, owner="", steps=[], answer="",
                      question="", result="", artifacts=[], offer=None, tried=[], forced=False, blocked=False)


def release(task: Row, target: str = "") -> None:
    """重新开放并保留进度和事件历史。"""
    task.update(state="open", owner="", offer=None, target=target, question="", blocked=False)
    task.pop("claimed_at", None)
    task.pop("updated_at", None)


def mutate(room: Row, actor: str, data: Row, eid: str) -> None:
    """以任务修订号和归属守卫状态迁移。"""
    op = data["op"]
    if op == "add":
        require(room["mode"] == "divide")
        add(room, data, eid)
        return
    task = room["tasks"].get(data.get("task"))
    require(task and task["rev"] == data.get("base"), "REQUEST_CONFLICT")
    offer = task["offer"]
    if op == "assign":
        require(actor == "human" and task["state"] != "done" and room["mode"] == "divide")
        require(data.get("target") in room["seats"])
        release(task, data["target"])
        task.update(tried=[], forced=False)
    elif op in ("take", "decline"):
        require(task["state"] == "open" and ready(room, task) and not task["blocked"])
        require(offer and offer["seat"] == actor, "REQUEST_CONFLICT")
        task["offer"] = None
        if op == "take":
            task.update(owner=actor, state="doing")
        else:
            task["tried"].append(actor)
    elif op == "answer":
        require(actor == "human", "PERMISSION_DENIED")
        require(task["state"] == "asking")
        task.update(answer=text(data, "content"), state="doing")
    else:
        require(task["owner"] == actor and task["state"] in ("doing", "asking"), "PERMISSION_DENIED")
        if op == "drop":
            require(room["mode"] == "divide")
            task["steps"].append(text(data, "content"))
            release(task)
            task["tried"].append(actor)
        else:
            require(task["state"] == "doing")
            progress(task, op, data)
    task["rev"] = eid


def progress(task: Row, op: str, data: Row) -> None:
    """结果文件仅保存引用，不接收任意文件读取请求。"""
    body = text(data, "content")
    if op == "step":
        task["steps"].append(body)
    elif op == "ask":
        task.update(question=body, answer="", state="asking")
    elif op == "done":
        refs = data.get("artifacts", [])
        require(isinstance(refs, list) and len(refs) <= 20)
        require(all(isinstance(r, str) and 0 < len(r) <= 256 for r in refs))
        task.update(state="done", result=body, artifacts=refs)
    else:
        raise ValueError("INVALID_ARGUMENT")


def expire(task: Row, now: int, eid: str) -> None:
    """邀请超时仅提醒一次，绝不回收已经在执行的外部任务。"""
    old = task["offer"]
    if not old or old["due"] > now:
        return
    if not old["reminded"]:
        old.update(reminded=True, due=now + 30)
    else:
        task["tried"].append(old["seat"])
        task["offer"] = None
    task["rev"] = eid


def schedule(room: Row, now: int, eid: str) -> None:
    """使用席位顺序和事件时间调度，重放时不读取本机时钟。"""
    if room["status"] in ("paused", "completed", "review"):
        return
    tasks = list(room["tasks"].values())
    if tasks and all(t["state"] == "done" for t in tasks):
        reviewer = next((s for s, member in room["seats"].items()
                         if member["provider"] != "unbound" and member["level"] >= 1), "")
        if not reviewer:
            room["status"] = "waiting"
            return
        room.update(status="review", review=eid, reviewer=reviewer)
        return
    for task in tasks:
        expire(task, now, eid)
    busy = {t["owner"] for t in tasks if t["state"] in ("doing", "asking")}
    reserved = {t["offer"]["seat"] for t in tasks if t["offer"]}
    for t in tasks:
        if not (t["state"] == "open" and ready(room, t) and not t["offer"] and not t["blocked"]):
            continue
        if len(busy | reserved) >= room["parallel"]:
            break
        choices = [s for s, seat in room["seats"].items()
                   if (not t["target"] or s == t["target"]) and seat["level"] >= 1
                   and seat["provider"] != "unbound"]
        if not choices:
            continue
        free = [s for s in choices if s not in busy | reserved and s not in t["tried"]]
        if free:
            t.update(offer=dict(seat=free[0], due=now + 45, reminded=False), rev=eid)
            reserved.add(free[0])
        elif not busy and not reserved:
            if choices and not t["forced"]:
                t.update(owner=choices[0], state="doing", forced=True, rev=eid, updated_at=now)
                busy.add(choices[0])
            else:
                t.update(blocked=True, rev=eid)
    doing = any(t["state"] == "doing" or t["offer"] for t in tasks)
    room["status"] = "waiting" if tasks and not doing else "running"
