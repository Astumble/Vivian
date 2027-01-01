"""Trusted desktop composition. No microphone, audio device or worker until local opt-in."""

from collections import deque
import time
from threading import Event, Thread, RLock
from uuid import uuid4

from native_app.live2d.profile import within, save, read
from vivian_agent.extensions.agents.vivian import memory_home, project_id
from .flow import PREFERENCES, Timeline, decide


class Host:
    def __init__(self, wb, plugins, memory):
        self.wb, self.plugins, self.memory = wb, plugins, memory
        self.live = None
        self.lock = RLock()
        self.logs = deque(maxlen=50)
        self.closed = False

    def enabled(self):
        items = self.plugins.request(dict(action="list")).get("items", [])
        return any(x["id"] == "live2d" and x["enabled"] for x in items)

    def start(self):
        with self.lock:
            if self.closed or not self.enabled():
                raise ValueError("请在插件中启用鲸语")
            if not self.live:
                self.live = Session(self)
                self.live.start()

    def stop(self):
        with self.lock:
            if self.live:
                old, self.live = self.live, None
                old.close()

    def close(self):
        self.closed = True
        self.stop()

    def request(self, data):
        try:
            if (
                set(data) != {"version", "op", "args"}
                or type(data["version"]) is not int
                or data["version"] != 1
                or not isinstance(data["args"], dict)
                or not isinstance(data["op"], str)
            ):
                raise ValueError("需要 v1 操作和参数对象")
            op, args = data["op"], data["args"]
            if op == "runtime.start":
                self.start()
                if args == {"capabilities": True}:
                    op, args = "session.capabilities", {}
            if op == "runtime.stop":
                self.stop()
            session = self.live
            if op in ("runtime.start", "runtime.stop", "state.get"):
                return dict(
                    ok=True,
                    version=1,
                    running=bool(session),
                    logs=list(self.logs),
                    **(session.status() if session else {}),
                )
            if not session and op=="session.capabilities" and not args:
                return dict(ok=True, version=1, running=False)
            if not session:
                raise ValueError("请先启动本机交互")
            from .commands import dispatch

            result = dispatch(session, op, dict(args))
            return dict(result or {}, ok=True, version=1)
        except Exception as e:
            error = describe(e)
            self.logs.appendleft(dict(at=time.strftime("%H:%M:%S"), message=error))
            return dict(ok=False, version=1, error=error)

    def bind(self, job, query, hits):
        active = self.live
        if not active:
            return ""
        try:
            return active.bind(job, query, len(hits))
        except Exception as exc:
            active.log("联动暂不可用", exc)
            return ""


def stage_feedback(stage):
    return dict(
        expression=stage.get("expression", "idle"),
        affect=stage.get("affect", 0),
        motion_remaining_ms=stage.get("motion_remaining_ms", 0),
        mouth_remaining_ms=stage.get("mouth_remaining_ms", 0),
    )


def describe(exc):
    if isinstance(exc, (ValueError, PermissionError, RuntimeError)) and type(exc) in (
        ValueError,
        PermissionError,
        RuntimeError,
    ):
        return str(exc)[:200]
    if isinstance(exc, FileNotFoundError):
        return "所选文件或本地依赖不存在，请检查收件箱与诊断"
    return type(exc).__name__ + "，请检查输入、焦点或重启本机交互"


class Session:
    def __init__(self, host):
        from .desktop import Desk
        from .studio import Studio
        from .models import LocalModels
        from .listening import Listener
        from .speech import Speech

        self.host, self.wb = host, host.wb
        base, workspace = memory_home(), self.wb.workspace.resolve()
        if workspace.is_relative_to(base) or base.is_relative_to(workspace):
            raise ValueError("语音数据目录必须在项目外")
        self.root = within(base, "interaction/" + project_id(workspace))
        self.root.mkdir(parents=True, exist_ok=True)
        self.config = within(self.root, "settings.json")
        self.prefs = PREFERENCES.copy()
        self.timeline = Timeline()
        self.desk = Desk(self.root)
        self.studio = Studio(workspace, self.root)
        self.models = LocalModels(self.root)
        self.speech = Speech(self.studio, self.models, self.timeline, self.stage, self.log)
        self.listener = Listener(self.models, self.speech.player, self.hear, self.barge, self.log)
        self.speech.on_spoken = self.spoken
        self.barged = None
        self.listener.on_empty = self.release_barge
        if self.config.exists():
            saved = read(self.config)
            self.prefs.update(saved["prefs"])
            self.speech.library.limits.update(saved["limits"])
        from .quick import Controls
        self.controls = Controls(self)
        self.flags = dict(read_aloud=False, prediction=False, gestures=True, busy=False, auto_send=False)
        self.draft = ""
        self.note = ""
        self.cancelled = Event()
        self.background = Event()
        self.last_decision = {}
        self.caption = ""
        self.current_job = None
        self.quiet_context = False
        self.recent = 0
        self.last_query = ""
        self.agent_ticket = None
        self.prepared = None
        self.delayed = None
        self.notices = {}
        self.batch_notice = None
        self.lock = RLock()
        self.watcher = Thread(target=self._watch, args=(self.wb.turns.events.cursor,), daemon=True)

    def start(self):
        self.started = time.time()
        self.watcher.start()
        self.log("本机交互已启动，默认关麦、静音、无窗口授权")

    def persist(self):
        save(self.config, dict(prefs=self.prefs, limits=self.speech.library.limits))

    def log(self, message, exc=None):
        self.host.logs.appendleft(
            dict(at=time.strftime("%H:%M:%S"), message=message + (" · " + describe(exc) if exc else ""))
        )

    def stage(self, op, **args):
        if self.cancelled.is_set() and op != "motion.stop":
            return {"ok": False}
        return self.host.plugins.request(dict(action="v1", op=op, args=args), stage=True)

    def status(self):
        from .commands import resources

        stage = self.stage("state.get")
        t = self.timeline.current
        return dict(
            prefs=self.prefs.copy(),
            limits=self.speech.library.limits.copy(),
            flags=self.flags.copy(),
            desktop=self.desk.status(),
            studio=self.studio.state(),
            library=self.speech.library.recent(self.studio.data["selected"]),
            input=dict(**self.listener.meter(), draft=self.draft, note=self.note),
            output=self.speech.status(),
            decision=self.last_decision,
            caption=self.caption,
            task=dict(turn=t.turn, id=t.task, character=t.character, paused=t.paused.is_set()) if t else {},
            stage=dict(
                model=stage.get("model"),
                ready=stage.get("ready"),
                active=stage.get("active"),
                action=stage.get("decision", {}).get("action"),
                **stage_feedback(stage),
            ),
            resources=resources(self),
        )

    def new(self, turn=None, task="console"):
        with self.lock:
            self.speech.cancel()
            self.prepared = None
            self.delayed = None
            self.dismiss()
            character = self.studio.current["binding"]
            return self.timeline.begin(turn or uuid4().hex, task, character)

    def confirm_prediction(self, text, style, preview):
        from .library import scope

        with self.lock:
            ticket, self.prepared = self.prepared, None
            if ticket and not preview and self.flags["prediction"] and self.timeline.valid(ticket):
                key = scope(self.studio.snapshot(identity_only=True), style)
                forecasts = self.speech.forecasts
                with forecasts.lock:
                    forecasts.prune()
                    row = forecasts.items.get((key, text))
                    if (
                        row
                        and row.owner == ticket.generation
                        and row.state in ("queued", "running", "ready")
                        and not row.stop.is_set()
                        and not row.claimed
                    ):
                        return ticket
            return self.new()

    def invalidate_background(self):
        with self.lock:
            self.background.set()
            self.background = Event()
            self.speech.warm(False)

    def halt(self, emergency=False):
        with self.lock:
            if emergency:
                self.controls.epoch = uuid4().hex
                self.controls.auto = False
                self.controls.pending = self.controls.result = None
                self.listener.stop.set()
            self.dismiss()
            self.speech.cancel()
            self.invalidate_background()
            self.delayed = None
            self.started = time.time()
        self.desk.stop()
        if emergency:
            self.host.plugins.room.drafts.change("clear")
            from .audio import Silent
            with self.lock:
                self.controls.revoke(True)
                self.flags["read_aloud"] = False
                self.speech.player.sink = Silent
            self.speech.cloud = None
            self.flags["auto_send"] = False
            self.draft = ""
            job = self.current_job
            if job and not job.done:
                Thread(target=job.interrupt, daemon=True).start()
            for row in self.studio.state()["tasks"]:
                if row["status"] in ("running", "paused"):
                    self.studio.control(row["id"], "cancel")
            self.stage("motion.stop")
            self.log("已停麦、停播、撤销桌面授权并请求取消当前任务")

    def close(self):
        self.cancelled.set()
        self.controls.revoke(True)
        self.halt()
        self.desk.close()
        self.speech.close()
        self.studio.close()
        self.watcher.join(0.6)
        self.log("交互已停止")

    def check_binding(self):
        model = self.stage("state.get").get("model")
        if model and model != self.studio.current["binding"]:
            raise ValueError("舞台角色与音色不符，请切换音色档案或加载绑定角色")

    def spoken(self, text):
        self.check_binding()
        self.listener.spoken = text
        self.listener.spoken_at = time.monotonic()
        self.recent = time.monotonic()

    def pause(self, value):
        t = self.timeline.current
        if t:
            (t.paused.set if value else t.paused.clear)()
        if self.desk.steps:
            if value:
                self.desk.pause()
            elif self.desk.paused:
                owner = self.desk.owner
                self.desktop_result(self.desk.resume(), owner)

    def barge(self):
        t = self.speech.player.active
        if self.prefs["interrupt"] and t and self.timeline.valid(t) and not t.paused.is_set():
            self.barged = t
            t.paused.set()
            self.log("检测到插话，已暂缓播放，等待识别")

    def release_barge(self):
        t, self.barged = self.barged, None
        if t and self.timeline.valid(t):
            t.paused.clear()

    def decide(self, text, **context):
        context.setdefault("recent", time.monotonic() - self.recent)
        context.setdefault("busy", self.flags["busy"])
        context.setdefault("playing", bool(self.speech.player.active))
        self.last_decision = decide(text, prefs=self.prefs, **context)
        return self.last_decision

    def hear(self, text, mode):
        if self.cancelled.is_set():
            return
        t = self.timeline.current
        paused = self.desk.paused or t and t.paused.is_set()
        d = self.decide(text, task="paused" if paused else "idle")
        action = d["action"]
        if action in ("silent", "listen"):
            self.barged = None
            if action == "silent":
                if d.get("keep_draft"):
                    self.draft = text
                self.delayed = None
                self.dismiss()
                self.quiet_context = not self.prefs["dnd"]
                job = self.current_job
                if t and t is self.agent_ticket and job and not job.done:
                    job.dialogue = d
                    self.speech.forecasts.invalidate(owner=t.generation)
                elif t:
                    self.speech.cancel(t)
            elif t and self.timeline.valid(t):
                t.paused.set()
            return
        if action in ("pause", "resume", "cancel", "interrupt"):
            self.barged = None
        elif self.barged:
            self.release_barge()
        if action == "cancel":
            self.halt(True)
        elif action in ("pause", "resume"):
            self.pause(action == "pause")
        elif action == "gesture":
            if self.flags["gestures"]:
                self.stage("motion.perform", scene=d["scene"], intensity=d["intensity"])
        elif action not in ("silent", "listen"):
            if action == "interrupt" and t:
                self.speech.cancel(t)
            if text.startswith(("更正", "改为")):
                text = text[2:].lstrip("为：， ")
                self.desk.correct(text)
                if self.desk.correction:
                    self.log("已更正输入草稿，请重新检查窗口范围并授权")
                    return
            self.draft = text
            # Always review unattended duplex audio. Wake and push-to-talk can be opted in.
            if self.flags["auto_send"] and mode in ("wake", "ptt") and action != "delay":
                self.send(text, self.note, True)

    def send(self, text, note, confirm):
        if confirm is not True or not text.strip() or len(text) > 2000 or not note:
            raise ValueError("请确认转录并选择当前项目的笔记")
        result = self.wb.turns.start(
            dict(agent="vivian", note_id=note, prompt=text, confirm=True, idempotency_key=uuid4().hex)
        )
        self.draft = ""
        return dict(turn=result["turn_id"])

    def bind(self, job, query, hits):
        with self.lock:
            if self.cancelled.is_set():
                return ""
            d = self.decide(
                query, hits=hits, repeated=query == self.last_query and time.monotonic() - self.recent < 10
            )
            self.last_query = query
            self.quiet_context = d["action"] == "silent" and not self.prefs["dnd"]
            t = self.agent_ticket = self.new(job.state["turn_id"], job.state["note_id"])
            self.current_job = job
            job.interaction = lambda op, args: self.tool(job, t, op, args)
            job.dialogue = d
            if self.flags["gestures"] and d["action"] != "silent":
                self.stage(
                    "emotion.set",
                    turn=t.turn,
                    scene=d["scene"],
                    intensity=d["intensity"],
                    text=query[:512],
                    valence=0 if d["scene"] != "comfort" else -d["emotion"],
                )
            if self.flags["prediction"] and self.flags["read_aloud"]:
                self.speech.forecast(t, query, d["prediction"])
            if d["action"] in ("deep", "brief"):
                return f"本轮交流偏好为约 {d['length']} 字，服从用户明确要求，保留必要细节。\n"
            return ""

    def tool(self, job, t, op, args):
        job.boundary()
        job.check()
        if self.cancelled.is_set() or not self.timeline.valid(t) or not self.host.enabled():
            raise PermissionError("联动失效")
        desk = self.desk
        if op == "state.get" and not args:
            stage = self.stage("state.get")
            return dict(
                ok=True,
                interaction_version=1,
                desktop=desk.status(model=True),
                character=stage.get("model"),
                motion=stage.get("decision", {}).get("action"),
                listening=self.listener.mode,
                speaking=bool(self.speech.player.active),
                **stage_feedback(stage),
            )
        if op == "desktop.observe" and set(args) == {"window"}:
            permitted = desk.status(model=True)["windows"]
            if args["window"] not in permitted:
                raise PermissionError("窗口授权已过期或未授权给主对话")
            return dict(ok=True, **desk.observe(args["window"], model=True))
        if op == "desktop.plan" and set(args) == {"steps"}:
            desk.plan(args["steps"], job)
            deadline = time.monotonic() + 120
            try:
                while desk.steps or desk.in_flight.locked():
                    if job.abort.wait(0.04) or time.monotonic() > deadline or not self.timeline.valid(t):
                        raise InterruptedError()
                    job.boundary()
                return dict(ok=True, status=desk.last["status"], count=len(desk.last.get("observations", [])))
            except Exception:
                desk.stop()
                raise
        if op == "desktop.stop" and not args:
            desk.stop()
            return dict(ok=True, status="stopped")
        if op == "speech.stop" and not args:
            self.speech.cancel(t)
            return dict(ok=True, status="stopped")
        if op == "speech.predict" and set(args) == {"query"} and self.flags["prediction"]:
            self.speech.forecast(t, args["query"][:200], self.prefs["predict"])
            return dict(ok=True, count=len(self.speech.forecasts))
        raise PermissionError("模型不可操作此接口")

    def _finish(self, event):
        job = self.current_job
        if not job or event["turn_id"] != job.state["turn_id"]:
            return
        t = self.agent_ticket
        if self.desk.owner is job:
            self.desk.revoke()
        if not self.timeline.valid(t):
            return
        if event["data"]["reason"] != "completed":
            self.speech.cancel(t)
            self.stage("motion.stop", turn=t.turn)
            return
        d = job.dialogue
        text = job.state.get("text", "")
        if d["action"] in ("silent", "gesture", "listen") or self.prefs["dnd"]:
            self.speech.forecasts.invalidate()
            return
        if self.controls.token and self.listener.mode=="live":
            self.controls.reason = "回答完成 · 继续倾听"
        if self.flags["read_aloud"] and text:
            self.caption = text
            if d["action"] == "delay":
                self.delayed = (t, text)
            else:
                self.check_binding()
                self.speech.reply(t, text)
        self.recent = time.monotonic()

    def dismiss(self, source=None):
        with self.lock:
            if source is None:
                self.notices.clear()
            else:
                self.notices.pop(source, None)
            if source in (None, "batch"):
                self.batch_notice = None

    def enqueue_notice(self, source, status):
        with self.lock:
            if not (self.quiet_context or self.prefs["dnd"] or self.cancelled.is_set()):
                self.notices[source] = status

    def desktop_result(self, result, owner):
        # Only the independent local console reports. Harness owns its own reply.
        if owner is None and result is self.desk.last and result.get("status") == "done":
            self.enqueue_notice("desktop", "done")
        return result

    def watch_batch(self, **args):
        with self.lock:
            self.speech.batch.start(**args)
            self.dismiss("batch")
            self.batch_notice = self.speech.batch.future

    def report_tasks(self):
        with self.lock:
            engine = self.speech
            future = self.batch_notice
            if future and future.done():
                self.batch_notice = None
                if engine.batch.future is future:
                    state = engine.batch.status()
                    if state["status"] in ("done", "failed"):
                        usable = any(r["status"] in ("pass", "cached") for r in state["rows"])
                        self.enqueue_notice("batch", state["status"] if usable else "failed")
            if not self.notices:
                return
            if self.quiet_context or self.prefs["dnd"] or self.cancelled.is_set():
                self.dismiss()
                return
            if (
                engine.player.active
                or (engine.job and not engine.job.done())
                or (engine.batch.future and not engine.batch.future.done())
                or self.host.plugins.room.drafts.until > time.monotonic()
                or self.desk.steps
                or self.desk.in_flight.locked()
                or self.delayed
                or (self.timeline.current and self.timeline.current.paused.is_set())
                or (self.current_job and not self.current_job.done)
                or (self.prepared and self.timeline.valid(self.prepared) and len(engine.forecasts))
            ):
                return
            source = next(iter(self.notices))
            state = self.notices[source]
            d = decide(
                "",
                task=state,
                prefs=self.prefs,
                busy=self.flags["busy"],
                recent=time.monotonic() - self.recent,
            )
            d.update(source=source, outcome=state)
            if d["action"] == "delay":
                self.last_decision = d
                return
            self.notices.pop(source, None)
            if d["action"] not in ("proactive", "gesture"):
                self.last_decision = d
                return
            phrases = {
                "training": ("音色训练完成，请试听。", "训练未完成，请查看日志。"),
                "batch": ("常用语预制完成，请查看质检候选。", "预制未通过，请查看质检和日志。"),
                "desktop": ("桌面任务已完成。", "桌面任务未完成。"),
            }
            turn = uuid4().hex
            self.recent = time.monotonic()
            if d["action"] == "proactive":
                self.caption = phrases[source][state == "failed"]
                self.log(self.caption)
            self.last_decision = d
            if self.flags["gestures"]:
                self.stage("motion.perform", turn=turn, scene=d["scene"], intensity=d["intensity"])
            if d["action"] == "proactive" and self.flags["read_aloud"]:
                ticket = self.timeline.begin(turn, source, self.studio.current["binding"])
                engine.say(ticket, self.caption)

    def _watch(self, cursor):
        events = self.wb.turns.events
        seen = set()
        while not self.cancelled.is_set() and not events.closed:
            try:
                try:
                    rows = events.after(cursor, 0.18)
                except ValueError:
                    cursor = events.cursor
                    self.halt()
                    continue
                self.controls.camera.check_timeout()
                for row in rows:
                    cursor = row["event_id"]
                    if row["type"] == "TurnFinished":
                        with self.lock:
                            self._finish(row)
                if self.delayed and not self.flags["busy"] and not self.speech.player.active:
                    t, text = self.delayed
                    self.delayed = None
                    if self.timeline.valid(t) and not self.prefs["dnd"]:
                        self.check_binding()
                        self.speech.reply(t, text)
                active = self.speech.player.active
                if active and self.timeline.valid(active):
                    try:
                        self.check_binding()
                    except ValueError as e:
                        self.speech.cancel(active)
                        self.log("已停止原角色的播放", e)
                for row in list(self.studio.data["tasks"].values())[-1:]:
                    if row["status"] in ("done", "failed") and row["id"] not in seen:
                        seen.add(row["id"])
                        if row["created"] >= self.started:
                            self.enqueue_notice("training", row["status"])
                self.report_tasks()
            except Exception as e:
                self.log("交互事件处理失败", e)
                self.cancelled.wait(0.35)
