"""蜂巢桌面接口。保留已创建的真实协作房间。"""
from typing import Any

from .rules import require, text
from .service import Hive, identity

Row = dict[str, Any]


def desktop(wb: Any, data: Row) -> Row:
    """仅接受真实房间的人类操作，旧演练记录留在原工作区。"""
    hive = Hive(wb.root, stopped=wb.flows.stopped)
    op = data["action"]
    if op == "list":
        return dict(rooms=hive.rooms())
    req = text(data, "request", 128, op != "open")
    if op == "create":
        require(data.get("members"))
        members = [dict(name=name, profile=identity("profile", "local", name), provider="unbound")
                   for name in data.get("members", [])]
        roster = data.get("candidates", [])
        require(all(n.strip() and n.strip() not in data["members"] for n in roster))
        candidates = {identity("profile", "local", n): dict(name=n, profile=identity("profile", "local", n),
                      provider="unbound", level=1) for n in roster}
        state = hive.create(req, goal=data.get("goal"), policy=data.get("policy", "fixed"),
                            mode=data.get("mode", "divide"), members=members, candidates=candidates)
    else:
        rid = text(data, "room", 64)
        require(not hive.inspect_room(rid)["demo"], "NOT_FOUND")
        if op != "open":
            require(op in ("resume", "pause", "send", "add", "answer", "assign", "invite",
                           "approve", "reject", "policy", "cursor"))
            payload = dict(data, op=op)
            if op == "invite" and data.get("target"):
                payload["profile"] = data["target"]
            hive.call(rid, "human", payload, req)
        state = hive.call(rid, "human")
    return dict(room=state)
