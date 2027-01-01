"""Volatile local desktop permissions. Never exposed to model or workflow tools."""

import time
from uuid import uuid4

from .capture import inputs
from .quality import canonical
from . import affect


class Controls:
    def __init__(self, session):
        self.s = session
        self.epoch = uuid4().hex
        self.token = self.note = ""
        self.result = None
        from .face import Camera

        self.camera = Camera(self)
        self.last_direct = 0
        self.last_digest = None
        self.greeting = 0
        self.message = ""
        self.expires = 0
        self.s.listener.context = self.signal
        self.s.listener.on_fault = self.fault
        self.s.listener.on_first = self.warm_recognizer
        self.paused = self.auto = self.output = False
        self.reason = ""
        self.ended = False
        self.pending = None

    def warm_recognizer(self, stop):
        if stop is self.s.listener.stop and not stop.is_set():
            try:
                self.s.speech.schedule(self.s.models.prepare_asr, "zh", stop.is_set)
            except (ValueError, RuntimeError):
                self.s.log("识别预热暂缓，收到语音后加载")

    def fault(self) -> None:
        owner = self.s.listener.stop
        with self.s.lock:
            if owner is not self.s.listener.stop or not owner.is_set():
                return
            self.epoch = uuid4().hex
            self.token = self.note = ""
            self.paused = self.auto = False
            self.pending = self.result = None
            self.s.flags["auto_send"] = False
            self.release_output()
            self.reason = "收音已停，请手动重试"

    def status(self) -> dict:
        s = self.s
        room = s.host.plugins.room
        stage = room.stage
        screens = {
            name: {
                k: r.get(k)
                for k in ("size", "quality", "degraded", "fps", "source", "atlases", "spikes")
            }
            for name, r in (stage.live() if stage else {}).items()
        }
        if self.pending and time.monotonic() - self.pending[2] > 4:
            self.result = dict(text=self.pending[1], kind="review")
            self.pending = None
            self.reason = "目标核对超时，留在本机"
        return dict(
            screens=screens,
            epoch=self.epoch,
            token=self.token,
            note=self.note,
            ended=self.ended,
            meter=s.listener.meter(),
            auto=self.auto or bool(s.flags["auto_send"]),
            paused=self.paused,
            ready=bool(self.result),
            camera=self.camera.status() if self.camera else dict(active=False),
            greeting=self.message if time.monotonic() < self.expires else "",
            reason=self.reason,
            speaker=s.speech.status()["speaker"],
        )

    def revoke(self, all_devices: bool = False) -> None:
        self.epoch = uuid4().hex
        self.token = self.note = self.reason = ""
        self.result = self.pending = None
        self.last_direct = 0
        self.last_digest = None
        self.message = ""
        self.paused = self.auto = self.ended = False
        s = self.s
        s.flags["auto_send"] = False
        s.note = ""
        s.listener.mute()
        s.listener.on_text = s.hear
        s.listener.on_end = lambda: None
        self.release_output()
        if all_devices:
            if self.camera:
                self.camera.stop()
            affect.reset()

    def release_output(self) -> None:
        if self.output:
            from .audio import Silent

            self.s.speech.cancel()
            self.s.flags["read_aloud"] = False
            self.s.speech.player.sink = Silent
            self.output = False

    def begin(
        self,
        epoch: str,
        mode: str,
        note: str,
        confirm: bool,
        device: int = -1,
        automatic: bool = False,
        speaker: bool = False,
    ) -> dict:
        s = self.s
        if (
            epoch != self.epoch
            or s.cancelled.is_set()
            or confirm is not True
            or type(automatic) is not bool
            or type(speaker) is not bool
            or not isinstance(note, str)
            or len(note) > 200
            or mode not in ("dictate", "live")
            or mode == "dictate"
            and (speaker or automatic)
            or mode == "live"
            and not note
        ):
            raise PermissionError("请重新核对当前对话和设备授权")
        self.revoke()
        token = self.token = uuid4().hex
        self.note, self.auto = note, automatic

        def deliver(text, source, signal=None):
            with s.lock:
                if token != self.token or s.cancelled.is_set():
                    return
                if source == "dictate":
                    self.result = dict(text=text, kind="dictate")
                else:
                    self.live(text, signal)

        def ended():
            if self.token == token:
                self.ended = True

        s.listener.on_text, s.listener.on_end = deliver, ended
        try:
            if speaker:
                from .audio import Speaker

                if s.speech.player.sink is not Speaker:
                    Speaker.prime()
                s.speech.player.sink = Speaker
                self.output = s.flags["read_aloud"] = True
            s.listener.start(mode, "薇薇安", s.prefs["pause_ms"], index=device)
        except Exception:
            self.revoke()
            raise
        return self.status()

    def signal(self) -> dict | None:
        if not self.camera.proc:
            return None
        row = self.camera.snapshot()
        source = self.camera.expression
        row["speaking"] = bool(source and self.camera.lips >= source.window
                               and time.monotonic() - self.camera.lips < 1.2)
        return row

    def live(self, text: str, signal: dict | None) -> None:
        from .multimodal import addressed, NAME

        s = self.s
        now = time.monotonic()
        action, self.reason = addressed(text, signal, now - self.last_direct < 10 or bool(s.barged))
        if action in ("cancel", "pause", "resume", "listen", "silent"):
            s.barged = None
            if action == "cancel":
                s.halt(True)
            elif action == "silent":
                s.quiet_context = True
                s.speech.cancel()
                s.dismiss()
            else:
                if action == "pause":
                    self.paused = True
                    self.pending = self.result = None
                    self.reason = "已暂停，仍在收音。请说“薇薇安，继续”或手动停止"
                elif action == "resume":
                    self.paused = False
                    self.reason = "已继续，不会补发暂停前的片段"
                # Never resume a pending desktop operation from an unconfirmed transcript.
                ticket = s.timeline.current
                if ticket:
                    (ticket.paused.clear if action == "resume" else ticket.paused.set)()
            return
        if self.paused:
            self.reason = "已暂停，未提交。请说“薇薇安，继续”或手动停止"
            return
        body = NAME.sub("", text)
        if (
            action == "submit"
            and now - self.last_direct < 6
            and hash(canonical(body)) == self.last_digest
        ):
            s.release_barge()
            self.reason = "重复片段，未再次提交"
            return
        if action == "submit" and s.barged:
            s.speech.cancel(s.barged)
            s.barged = None
        else:
            s.release_barge()
        if (
            action == "submit"
            and self.auto
            and not s.prefs["dnd"]
            and not s.flags["busy"]
            and not self.pending
            and not self.result
            and not s.desk.pending
            and not (s.current_job and not s.current_job.done)
        ):
            key = uuid4().hex
            self.pending = (key, body, now)
            self.result = dict(id=key, kind="send")
            self.reason += " · 等待核对目标"
        elif not self.result:
            self.result = dict(text=text, kind="review")
            self.reason += " · 待确认"

    def commit(self, token: str, id: str, note: str) -> dict:
        s = self.s
        if (
            not self.auto
            or self.paused
            or not self.pending
            or token != self.token
            or note != self.note
            or id != self.pending[0]
            or s.listener.mode != "live"
            or s.listener.stop.is_set()
            or s.cancelled.is_set()
            or s.prefs["dnd"]
            or s.flags["busy"]
            or s.desk.pending
            or time.monotonic() - self.pending[2] > 4
        ):
            raise PermissionError("目标或本次授权失效，未提交")
        _, text, _ = self.pending
        self.pending = None
        try:
            result = s.send(text, note, True)
        except Exception:
            self.auto = False
            self.result = dict(text=text, kind="review")
            self.reason = "提交未确认，已暂停自动发送"
            raise
        self.last_direct = time.monotonic()
        self.last_digest = hash(canonical(text))
        self.reason = "已提交 · 等待回答"
        return result

    def quiet(self) -> bool:
        s = self.s
        return bool(
            s.cancelled.is_set()
            or self.paused
            or s.quiet_context
            or s.flags["busy"]
            or s.prefs["dnd"]
            or s.prefs["initiative"] < 0.5
            or s.notices
            or s.delayed
            or s.desk.pending
            or s.desk.steps
            or s.speech.player.active
            or s.listener.hold
            or s.barged
            or self.pending
            or s.current_job
            and not s.current_job.done
            or s.speech.job
            and not s.speech.job.done()
            or s.host.plugins.room.drafts.until > time.monotonic()
        )

    def observe(self, camera, proc, tag: str) -> None:
        from .multimodal import initiative
        from threading import Thread

        s = self.s
        with s.lock:
            if proc is not camera.proc or s.cancelled.is_set():
                return
            stage = s.host.plugins.room.stage
            if stage and s.flags["gestures"]:
                stage.attend("face", tag if tag not in ("unknown", "") else "")
            now = time.monotonic()
            action = initiative(
                tag, camera.greet, camera.remote, self.quiet(), now - s.recent, s.prefs["cooldown"]
            )
            if action == "gesture":
                return
            s.recent = self.greeting = now

            def guard():
                if (
                    proc is not camera.proc
                    or self.quiet()
                    or s.recent != now
                    or time.monotonic() - now > 8
                    or (action == "remote" and not camera.remote)
                ):
                    raise InterruptedError()

            def greet():
                phrase = "欢迎回来。"
                if action == "remote":
                    import os
                    from vivian_agent.extensions.agents.review import request_text, credential

                    try:
                        guard()
                        if credential()[1]:
                            return
                        s.wb.notes.read_meta(camera.note)
                        phrase = request_text(
                            dict(
                                model=os.getenv("VIVIAN_MODEL", "deepseek-flash"),
                                stream=True,
                                max_tokens=64,
                                system="根据观察用一句中文简短问候。不要猜测身份或心理。",
                                messages=[dict(role="user", content="观察到有人离开后返回。")],
                            ),
                            guard,
                        ).strip()
                        if not phrase or len(phrase) > 48:
                            return
                    except Exception:
                        return
                with s.lock:
                    try:
                        guard()
                    except InterruptedError:
                        return
                    self.message, self.expires = phrase, time.monotonic() + 6
                    if s.flags["read_aloud"]:
                        s.speech.say(s.new(task="welcome"), phrase)

            Thread(target=greet, daemon=True).start()

    def face(self, op: str, args: dict) -> dict:
        if op == "face.devices" and not args:
            return self.camera.devices()
        with self.s.lock:
            if op == "face.start":
                self.camera.start(**args)
            elif op == "face.stop" and not args:
                self.epoch = uuid4().hex
                self.camera.stop()
            elif op == "face.local" and not args:
                self.camera.remote = False
            elif op == "face.calibrate" and not args and self.camera.proc:
                self.camera.proc.stdin.write("calibrate\n")
                self.camera.proc.stdin.flush()
            else:
                raise ValueError("请先开启面捕")
            return self.camera.status()

    def dispatch(self, op: str, args: dict) -> dict:
        if op.startswith("face."):
            return self.face(op, args)
        with self.s.lock:
            if op == "live.commit":
                return self.commit(**args)
            if op == "session.capabilities" and not args:
                return self.status()
            if op == "capture.clear" and not args:
                affect.clear_devices()
                return {}
            if op == "capture.devices" and not args:
                return dict(devices=inputs())
            if op == "capture.begin":
                return self.begin(**args)
            if not self.token or args != {"token": self.token}:
                raise PermissionError("本次授权已失效")
            if op == "capture.end":
                if self.s.listener.mode == "dictate":
                    self.s.listener.hold = False
                else:
                    self.revoke()
            elif op == "capture.cancel":
                self.revoke()
            elif op == "capture.take":
                result, self.result = self.result, None
                if result and result["kind"] == "dictate":
                    self.s.listener.stop.set()
                    self.s.listener.mode = "off"
                return dict(result=result)
            else:
                raise ValueError("未知操作")
            return self.status()
