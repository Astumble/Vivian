"""席位和房间策略。每次入席取房间、宿主与个人的权限交集。"""
from typing import Any

Row = dict[str, Any]
POLICIES = ("fixed", "invite", "approval", "auto")


def require(condition: Any, code: str = "INVALID_ARGUMENT") -> None:
    """统一使用宿主已经声明的错误码。"""
    if not condition:
        raise ValueError(code)


def text(data: Row, key: str, limit: int = 4000, required: bool = True) -> str:
    """拒绝空白必填项和超限内容，不执行消息正文。"""
    value = data.get(key, "")
    require(isinstance(value, str) and len(value) <= limit and (not required or value.strip()))
    return value.strip()


def number(data: Row, key: str, default: int, low: int, high: int) -> int:
    """布尔值不能用作额度。"""
    value = data.get(key, default)
    require(type(value) is int and low <= value <= high)
    return value


def seat(room: Row, profile: Row, parent: str, eid: str) -> str:
    """长期角色可跨房间复用，临时身份与当前房间绑定，外部会话独立。"""
    key = "s" + str(len(room["seats"]) + 1)
    temporary = profile.get("temporary", False)
    require(type(temporary) is bool and len(room["seats"]) < room["capacity"])
    depth = 0 if parent == "human" else room["seats"][parent]["depth"] + 1
    require(depth <= room["depth"])
    name = text(profile, "name", 40)
    require(all(s["name"] != name for s in room["seats"].values()))
    if temporary:
        require(sum(s["temporary"] for s in room["seats"].values()) < room["temporary"])
    profile_id = room["id"] + "/" + key if temporary else text(profile, "profile", 64)
    level = min(room["level"], number(profile, "level", 1, 0, 4))
    room["seats"][key] = dict(name=name, profile=profile_id, temporary=temporary, host="local",
                              workspace=room["id"] + "/" + key, depth=depth, level=level, session=eid + key,
                              provider=text(profile, "provider", 60, False) or "offline", credential="")
    room["cursors"][key] = 0
    return key


def create(data: Row, eid: str) -> Row:
    """初始角色名单由人确认。候选名单仅含显式提供的身份。"""
    members = data.get("members", [])
    require(isinstance(members, list) and members and all(isinstance(s, dict) for s in members))
    policy = data.get("policy", "fixed")
    mode = data.get("mode", "divide")
    require(policy in POLICIES and mode in ("divide", "blind"))
    candidates = data.get("candidates", {})
    require(isinstance(candidates, dict) and len(candidates) <= 32)
    room: Row = dict(id=eid, goal=text(data, "goal", 500), seats={}, candidates=candidates,
                     mode=mode, policy=policy, status="running", tasks={}, messages=[], cursors={"human": 0},
                     review="", reviewer="", summary="", conflicts=[], requests={}, turns=0,
                     level=number(data, "level", 2, 0, 4), capacity=number(data, "capacity", 6, 1, 16),
                     temporary=number(data, "temporary", 3, 0, 16), depth=number(data, "depth", 2, 0, 4),
                     parallel=number(data, "parallel", 3, 1, 16), paused_at=0, revision=eid, seq=1,
                     demo=data.get("demo") is True)
    for profile in members:
        seat(room, profile, "human", eid)
    return room


def team(room: Row, actor: str, data: Row, eid: str) -> None:
    """仅信任宿主提供的候选资料。审批与策略变化不能扩大现有文件权限。"""
    op = data["op"]
    human = actor == "human"
    if op == "bind":
        require(human and data.get("target") in room["seats"], "PERMISSION_DENIED")
        member = room["seats"][data["target"]]
        member.update(session=eid, credential=text(data, "credential", 64), provider="mcp")
        return
    require(room["mode"] == "divide", "PERMISSION_DENIED")
    if op == "policy":
        require(human and data.get("policy") in POLICIES, "PERMISSION_DENIED")
        room.update(policy=data["policy"], requests={})
        return
    if op in ("approve", "reject"):
        require(human, "PERMISSION_DENIED")
        item = room["requests"].pop(text(data, "target", 64), None)
        require(item, "REQUEST_CONFLICT")
        if op == "approve":
            seat(room, item["profile"], item["actor"], eid)
        return
    require(human or room["policy"] != "fixed", "PERMISSION_DENIED")
    if not human:
        sponsor = room["seats"][actor]
        require(not sponsor["temporary"] and sponsor["depth"] < room["depth"], "PERMISSION_DENIED")
    candidate = room["candidates"].get(text(data, "profile", 64, False))
    if candidate is None:
        require((human or room["policy"] in ("auto", "approval")) and not data.get("profile"),
                "PERMISSION_DENIED")
        candidate = dict(name=text(data, "name", 40), temporary=True, level=1, provider="unbound")
    if not human:
        candidate = dict(candidate, level=min(candidate.get("level", 1), room["seats"][actor]["level"]))
    if not human and room["policy"] == "approval":
        pending = [entry["profile"] for entry in room["requests"].values()]
        members = list(room["seats"].values()) + pending
        require(len(members) < room["capacity"] and all(m["name"] != candidate["name"] for m in members))
        if candidate.get("temporary"):
            require(sum(bool(m.get("temporary")) for m in members) < room["temporary"])
        room["requests"][eid] = dict(actor=actor, profile=candidate)
    else:
        seat(room, candidate, actor, eid)
