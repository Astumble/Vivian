"""本地宿主入口。绑定席位身份，校验每次操作，按需推进超时并提供五工具共享查询。"""
from collections.abc import Callable
from hashlib import sha256
from hmac import compare_digest
from pathlib import Path
import time
from typing import Any
from uuid import uuid4

from vivian_agent.infrastructure.hive_store import append, events, read_events, rooms, transaction
from .engine import apply, replay, view
from .rules import require

Row = dict[str, Any]


def identity(room: str, actor: str, request: str) -> str:
    """请求号在房间和席位内唯一，创建请求以空房间名为作用域。"""
    return sha256(f"{room}/{actor}/{request}".encode()).hexdigest()[:32]


class Hive:
    """调用方仅能在宿主选定的工作区操作房间。"""

    def __init__(self, root: Path, clock: Callable[[], float] = time.time,
                 stopped: Callable[[], bool] | None = None) -> None:
        """复用工作台根目录，测试可注入时钟。"""
        self.root = root.resolve(strict=True)
        self.clock = clock
        self.stopped = stopped or (lambda: False)

    def rooms(self) -> list[Row]:
        """只给本地桌面调用的房间列表。"""
        return rooms(self.root)

    def inspect_room(self, room: str) -> Row:
        """本机桌面预检，保留人类观察者的可见性边界。"""
        state = replay(read_events(self.root, room))
        require(state, "NOT_FOUND")
        return view(state, "human")

    def create(self, request: str, **settings: Any) -> Row:
        """每次创建必须由本地宿主指定初始成员、模式和权限上限。"""
        return self.call("", "human", dict(settings, op="create"), request)

    def bind(self, room: str, seat: str, secret: str) -> None:
        """仅限本地受信任的宿主。重新绑定会让旧会话失去访问权。"""
        require(len(secret) >= 32)
        require(not self.call(room, "human")["demo"], "PERMISSION_DENIED")
        self.call(room, "human", dict(op="bind", target=seat, credential=sha256(secret.encode()).hexdigest()))

    def call(self, room: str, actor: str, data: Row | None = None, request: str = "",
             *, secret: str | None = None, cursor: int = 0) -> Row:
        """同一请求重试返回当前投影，拒绝复用请求号提交不同内容。"""
        create = not room and data and data["op"] == "create"
        request = request or uuid4().hex
        require(isinstance(request, str) and 0 < len(request) <= 128 and type(cursor) is int and cursor >= 0)
        eid = identity(room, actor, request)
        room = room or eid
        now = int(self.clock())
        conflict = False
        with transaction(self.root) as db:
            log = events(db, room)
            require(log or create, "NOT_FOUND")
            state = replay(log)
            if secret is not None:
                grant = state["seats"].get(actor, {}).get("credential", "")
                require(grant and compare_digest(grant, sha256(secret.encode()).hexdigest()), "PERMISSION_DENIED")
            require(actor == "human" or actor in state["seats"], "PERMISSION_DENIED")
            previous = next((e for e in log if e["id"] == eid), None)
            if previous:
                require(previous["data"] == data and eid not in state["conflicts"], "REQUEST_CONFLICT")
            else:
                frozen = self.stopped()
                require(not frozen or data is None or data["op"] == "pause", "PERMISSION_DENIED")
                if state and not frozen and not state["demo"]:
                    state = self._tick(db, state, now)
                if data is not None:
                    event = dict(id=eid, actor=actor, seq=state.get("seq", 0) + 1, at=now, data=data)
                    try:
                        state = apply(state, event)
                    except ValueError as err:
                        if str(err) != "REQUEST_CONFLICT" or not data.get("base"):
                            raise
                        conflict = True
                    append(db, room, event)
        require(not conflict, "REQUEST_CONFLICT")
        return dict(view(state, actor, cursor), event_id=eid if data else "")

    @staticmethod
    def _tick(db: Any, state: Row, now: int) -> Row:
        """没有 Agent 调用时，桌面轮询同样能处理任务过期。"""
        due = any(t["offer"] and t["offer"]["due"] <= now for t in state["tasks"].values())
        if state["status"] != "running" or not due:
            return state
        event = dict(id=uuid4().hex, seq=state["seq"] + 1, at=now, actor="host", data={"op": "tick"})
        updated = apply(state, event)
        append(db, state["id"], event)
        return updated


class Connection:
    """MCP 将一个连接固定到一个房间和席位，不能由参数切换身份。"""

    def __init__(self, hive: Hive, room: str, actor: str, secret: str) -> None:
        """凭证仅存在于宿主进程内。"""
        require(actor not in ("human", "host") and secret and room, "PERMISSION_DENIED")
        self.hive, self.room, self.actor, self.secret = hive, room, actor, secret

    def call(self, data: Row | None = None, request: str = "", cursor: int = 0) -> Row:
        """每次调用重新检查绑定，禁止越过宿主操作边界。"""
        if data:
            allowed = ("send", "add", "take", "step", "done", "drop", "ask", "invite", "decline",
                       "review", "cursor")
            require(data.get("op") in allowed, "PERMISSION_DENIED")
        return self.hive.call(self.room, self.actor, data, request, secret=self.secret, cursor=cursor)

    def poll(self, questions: list[str], cursor: int) -> Row:
        """先处理有效的回答与来问，找不到等待对象时返回可做事项。"""
        state = self.call()
        tasks = [t for t in state["tasks"].values() if t["owner"] == self.actor
                 or (t["offer"] or {}).get("seat") == self.actor]
        result = dict(cursor=state["seq"], tasks=tasks, review=state["reviewer"] == self.actor)
        if state["status"] in ("paused", "completed") or self.hive.stopped():
            return dict(result, status="completed" if state["status"] == "completed" else "paused")
        messages = state["messages"]
        mine = {m["id"] for m in messages if m["kind"] == "question" and m["actor"] == self.actor}
        ids = mine.intersection(questions)
        replies = [m for m in messages if m["reply_to"] in ids and m["kind"] in ("answer", "withdraw")]
        incoming = [m for m in messages if m["kind"] == "question" and m["open"] and m["seq"] > cursor
                    and m["actor"] != self.actor and (self.actor in m["wake"] or m["to"] == "*")]
        if replies or incoming:
            status = "incoming" if incoming else "answered" if replies[0]["kind"] == "answer" else "cancelled"
            return dict(result, status=status, messages=incoming + replies)
        return dict(result, status="waiting" if ids else "actionable")
