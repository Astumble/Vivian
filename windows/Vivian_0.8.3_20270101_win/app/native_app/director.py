"""Nonblocking local motion policy. It observes events without forwarding note contents."""
from collections import deque
from dataclasses import replace
import random
from threading import Event, Lock, Thread
import time

from vivian_agent.extensions.agents.expression import Expression, trajectory


class Director:
    def __init__(self, events, room):
        self.events = events
        self.room = room
        self.lock = Lock()
        self.stopping = Event()
        self.thread = None
        self.enabled = False
        self.intent = Expression()
        self.label = "平静"
        self.source = "待机"
        self.pending = None
        self.model_turns = set()
        self.reactions = {}
        self.detached = deque(maxlen=64)
        self.current = ""
        self.deadline = 0

    def enable(self, value):
        with self.lock:
            if self.stopping.is_set():
                return
            self.enabled = value
            self.current = ""
            self.pending = None
            self.model_turns.clear()
            self.reactions.clear()
            if value:
                self.source = "待机"
                self.deadline = time.monotonic() + 3
                if not self.thread:
                    self.thread = Thread(target=self._watch, args=(self.events.cursor,), daemon=True)
                    self.thread.start()
            else:
                self.intent = Expression()
                self.label, self.source = "平静", "已暂停"
                self.room.send("stop")

    def close(self):
        self.stopping.set()
        self.enabled = False
        if self.thread:
            self.thread.join(timeout=1)

    def switch_context(self, note: str) -> None:
        # Same lock order as _step: first the director, then the room.
        with self.lock:
            self.detached.extend(self.reactions)
            self.detached.extend(self.model_turns)
            if self.pending and self.pending[0]:
                self.detached.append(self.pending[0])
            self.reactions.clear()
            self.model_turns.clear()
            self.pending = None
            if self.current:
                self.detached.append(self.current)
                self.room.request(dict(action="v1", op="motion.stop", args=dict(turn=self.current)))
            self.current = ""
            self.intent = Expression()
            if self.enabled:
                self.label, self.source = "平静", "待机"
                self.deadline = time.monotonic() + 3
            self.room.clear_inputs(note)

    def observe(self, turn: str, text: str, *, note: str | None = None) -> None:
        from native_app.live2d.policy import meaning
        with self.lock:
            if turn in self.detached or turn in self.reactions:
                return
            if hasattr(self.room, "submitted") and not self.room.submitted(text, turn, note):
                self.detached.append(turn)
                return
            if self.enabled:
                scene,_ = meaning(text[-512:], "idle")
                self.reactions[turn] = scene
                if scene in ("comfort", "quiet"):
                    self.label, self.source = ("关切", "安慰") if scene=="comfort" else ("平静", "静默")

    def explicit(self, turn):
        with self.lock:
            if self.enabled:
                self.current = turn
                self.model_turns.add(turn)
                if self.pending and self.pending[0] == turn:
                    self.pending = None

    def suggest(self, turn, intent):
        if not isinstance(intent, Expression):
            raise ValueError("invalid motion intent")
        with self.lock:
            if self.enabled and turn not in self.detached:
                self.model_turns.add(turn)
                self._queue(turn, intent, "模型意图")

    def _queue(self, turn, intent, source):
        self.intent = intent
        self.label = ("愉快" if intent.mood > .25 else "担心" if intent.mood < -.25
                      else "专注" if intent.energy > .48 else "平静")
        self.source = source
        if source=="安慰":
            self.label="关切"
        self.pending = (turn, intent, time.monotonic() + 10)
        self.deadline = time.monotonic() + random.uniform(12, 22)

    def accept(self, event):
        kind, data, key = event["type"], event["data"], event["turn_id"]
        with self.lock:
            if not self.enabled or key in self.detached:
                return
            if kind == "TurnStarted" and key not in self.model_turns:
                if self.current and self.current!=key:
                    self.room.request(dict(action="v1",op="motion.stop",args=dict(turn=self.current)))
                # Vivian submits its own authorized text through observe(). Do not
                # race its background classifier with a generic thinking gesture.
                if key in self.reactions or (data.get("agent") == "vivian" and hasattr(self.room, "submitted")):
                    return
                self._queue(key, Expression(self.intent.mood * .5, .53, .28, .36, -.22), "思考")
            elif kind == "ApprovalRequested":
                if self.reactions.get(key) in ("comfort","quiet") or key in self.model_turns:
                    return
                self._queue(key, Expression(.05, .58, -.32, .22, .52), "等待确认")
            elif kind == "TurnFinished":
                reason = data.get("reason")
                chosen = key in self.model_turns
                self.model_turns.discard(key)
                scene = self.reactions.pop(key,"idle")
                if reason == "cancelled":
                    if self.pending and self.pending[0] == key:
                        self.pending = None
                    self.room.request(dict(action="v1",op="motion.stop",args=dict(turn=key)))
                    self.intent, self.source, self.label = Expression(), "已取消", "平静"
                elif not chosen and scene in ("quiet","comfort"):
                    # The text path already handled this intent. Never replay it on completion.
                    self.label, self.source = ("关切", "安慰") if scene=="comfort" else ("平静", "静默")
                elif reason == "failed":
                    self._queue(key, Expression(-.53, .34, -.12, -.57, -.46, shake=.46), "任务异常")
                elif not chosen:
                    self._queue(key, Expression(.64, .68, nod=.76, speech=.5),
                                "问候" if scene=="greet" else "任务完成")

    def _step(self):
        with self.lock:
            now = time.monotonic()
            if not self.enabled or self.stopping.is_set():
                return
            if now >= self.deadline and not self.pending:
                intent = replace(self.intent, mood=self.intent.mood * .72, energy=.26,
                                 gaze_x=random.uniform(-.6, .6), gaze_y=random.uniform(-.2, .4),
                                 tilt=random.uniform(-.48, .48), speech=0, nod=0, shake=0, path=())
                self._queue("", intent, "自主观察")
            if not self.pending:
                return
            key, intent, expires = self.pending
            if expires < now:
                self.pending = None
                self.source = "动作超时，等候下一次意图"
                return
            status = self.room.send("status")
            if (not status.get("ready") or status.get("input_active")
                    or status.get("status") in ("queued", "playing", "stopping")):
                return
            scene = {"安慰":"comfort","问候":"greet","静默":"quiet","思考":"think","等待确认":"work",
                     "任务异常":"failure","任务完成":"success","自主观察":"idle"}.get(self.source)
            if scene and hasattr(self.room,"call"):
                result = self.room.request(dict(action="v1",op="motion.perform",args=dict(scene=scene,turn=key)))
            else:
                result = self.room.send("play", plan=trajectory(intent))
            if result.get("ok"):
                self.current = key
                self.pending = None

    def _watch(self, cursor):
        while not self.stopping.is_set():
            try:
                items = self.events.after(cursor, .35)
            except ValueError:
                cursor = self.events.cursor
                continue
            for item in items:
                cursor = item["event_id"]
                if item["type"] in ("TurnStarted", "ApprovalRequested", "TurnFinished"):
                    self.accept(item)
            self._step()
            if self.events.closed:
                return
