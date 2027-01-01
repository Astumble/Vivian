"""Version 1 host API shared between the Qt panel, workflow and approved tools."""

import json
import time
from collections import OrderedDict
from pathlib import Path

from native_app import companion
from native_app.interaction.attention import Intent
from .inputs import Inputs
from .learning import Brain
from .policy import Policy, meaning, text_shape
from .choreography import Motions, bounded, check_curve
from .generator import as_frames, operations
from .reaction import subscribe
from .profile import fish, slug, within
from .stage import Stage
from .jobs import Tasks
from .studio import Studio, FIELDS
from .contract import validate, help_api, LOCAL_ONLY, AUTHORING


class DraftTag(str):
    def __new__(cls, tag, shape):
        value = super().__new__(cls, tag)
        value.shape = shape
        return value


class DraftIntent(Intent):
    def predict(self, text: str) -> str:
        return DraftTag(self.classify(text), text_shape(text))

    def classify(self, text: str) -> str:
        tag = super().predict(text)
        if tag == "quote":
            return tag
        scene, _ = meaning(text, "idle")
        if scene == "comfort":
            return "concern"
        if scene == "quiet":
            return "quiet"
        if scene == "greet" and tag not in ("concern", "negative", "question", "success"):
            return "greet"
        return tag


def advancing(client: dict) -> bool:
    return bool(client.get("frames", 0) > 0 and not client.get("error")
                and client.get("visibility") != "hidden"
                and time.monotonic() - client.get("advanced", client.get("seen", 0)) < 2.5)


class Room(companion.Companion):
    def __init__(self, workspace, *, layer_provider=None):
        super().__init__()
        self.workspace = Path(workspace).resolve()
        self.storage = within(self.workspace, "VivianLive2D")
        self.stage = None
        self.drafts = Inputs(self.attend_draft, model=DraftIntent())
        self.cache = OrderedDict()
        self.brain = Brain(within(self.storage, "training"), bundled=True)
        self.motions = Motions(self.storage)
        self.paused = False
        self.follow = None
        self.policy = Policy(self.brain, self.storage, self.motions)
        self.tasks = Tasks(self.storage, self.work)
        self.studio = Studio(self.workspace, self.storage, layer_provider)

    def attend_draft(self, tag: str) -> None:
        # Drafts publishes under its own lock. Never take the room lock here.
        stage = self.stage
        if stage is None:
            return
        with stage.change:
            if stage is not self.stage or stage.closed or self.paused:
                return
            affect = self.follow.current_text() if self.follow and tag and tag != "typing" else {}
            stage.attend("draft", tag, self.policy.draft(stage.profile, tag, affect))

    def submitted(self, text: str, turn: str = "", note: str | None = None) -> bool:
        with self.lock:
            if not self.stage or self.closed or self.paused or turn in self.policy.blocked:
                return False
            return self.drafts.submit(text, turn, note)

    def switch_context(self, note: str) -> None:
        if self.motion:
            self.motion.switch_context(note)
        else:
            self.clear_inputs(note)

    def clear_inputs(self, note: str) -> None:
        with self.lock:
            self.drafts.switch(note)
            if self.follow:
                self.follow.reset()
            if self.stage:
                for lane in ("affect", "face"):
                    self.stage.attend(lane, "")

    def work(self, row, progress, cancel):
        if row["op"] == "motion.train":
            return self.motions.train(row["args"].get("clips", []), row["args"].get("seed", 311), progress)
        if row["op"] == "training.start":
            return self.brain.train(progress=progress, checkpoint=row["task"], **row["args"])
        return self.studio.run(row, progress, cancel)

    def suspend(self):
        self.tasks.stop()
        super().suspend()

    def close(self):
        self.drafts.close()
        super().close()
        self.tasks.close()

    def _open(self):
        if not self.stage:
            self._start_stage(fish())

    def _start_stage(self, profile):
        self.stage = Stage(profile, lambda: self.visible)
        self.stage.paused = self.paused
        self.port = companion.STAGE_PORT = self.stage.port
        companion.STAGE_KEY = self.stage.key.encode()
        self.follow = subscribe(self)

    def _release(self):
        self.drafts.submissions = False
        self.drafts.change("clear")
        if self.follow:
            self.follow.close()
            self.follow.reset()
            self.follow = None
        if self.stage:
            self.stage.close()
            self.stage = None
            companion.STAGE_KEY = b""
            self.policy = Policy(self.brain, self.storage, self.motions)
        super()._release()

    def status(self):
        clients = self.stage.live() if self.stage else {}
        packet = self.stage.packet if self.stage else {}
        elapsed = max(0, time.time() - packet.get("started", 0))
        length = packet.get("duration", 0)
        active = length > elapsed
        motion_end = packet.get("motionDuration", length) if packet.get("frames") else 0
        mouth_end = 0
        if packet.get("envelope"):
            mouth_end = packet.get("voiceStart", 0) + packet.get("voiceDuration", length)
        motion_left = max(0, round((motion_end - elapsed) * 1000))
        mouth_left = max(0, round((mouth_end - elapsed) * 1000))
        return dict(
            ok=True,
            running=bool(self.stage),
            port=self.port,
            ready=advancing(clients.get("pet" if self.visible else "panel", {})),
            pet=self.visible,
            through=self.through,
            active=active,
            status="playing" if active else "idle",
            motion_remaining_ms=motion_left,
            mouth_remaining_ms=mouth_left,
            expression=self.policy.last.get("scene", "idle") if motion_left else "idle",
            clients=clients,
            model=packet.get("model"),
            seq=packet.get("seq", 0),
            decision=self.policy.last,
            affect=self.policy.affect(),
            mode=self.policy.mode,
            motion_result=dict(self.stage.results.last) if self.stage else {},
            motion_paused=self.paused,
            motion_submissions=self.drafts.submissions,
            input_active=bool(self.stage and self.stage.cues.get("draft", {}).get("until", 0) > time.time()),
        )

    def send(self, action, **data):
        with self.lock:
            try:
                if self.closed:
                    raise ValueError("舞台已关闭")
                if action == "open":
                    self._open()
                if not self.stage:
                    return dict(ok=False, error="舞台已停止，点击重新连接即可启动")
                if action == "stop":
                    self.drafts.change("clear")
                    if self.follow:
                        self.follow.reset()
                    self.stage.publish()
                if action == "play":
                    self.stage.publish(**{k: v for k, v in data["plan"]["actions"][0].items() if k != "kind"})
                return self.status()
            except OSError, ValueError, KeyError:
                return dict(ok=False, error="舞台未就绪，请检查鲸语和本机模型")

    def request(self, payload):
        if payload.get("action") == "v1":
            try:
                return self.call(payload["op"], **payload.get("args", {}))
            except (TypeError, KeyError, OSError, ValueError) as error:
                return dict(ok=False, error=str(error) if type(error) is ValueError else "参数或资源无效")
        result = super().request(payload)
        if payload.get("action") == "pet" and result.get("ok"):
            # Enqueuing a Qt window request says nothing about its first visible frame.
            result["ready"] = self.visible == result["pet"] and self.status()["ready"]
        return result

    def tool(self, registry):
        def invoke(job, op, args):
            job.boundary()
            job.check()
            if op in LOCAL_ONLY:
                raise PermissionError("只能在本机查看和确认素材")
            turn = job.state["turn_id"]
            motion = op in ("motion.perform", "speech.sync", "emotion.set", "motion.stop")
            if motion:
                args = dict(args, turn=turn)
            result = dict(registry.request(dict(action="v1", op=op, args=args), stage=True))
            if result.get("ok") and self.motion and motion:
                self.motion.explicit(turn)
            for key in ("port", "frames", "clients", "started", "envelope"):
                result.pop(key, None)
            if not hasattr(job, "stage_tasks"):
                job.stage_tasks = set()
            if result.get("task") and (op in FIELDS or op in ("training.start", "task.resume")):
                job.stage_tasks.add(result["task"])

            def stop():
                with self.lock:
                    if self.stage and self.policy.turn == turn:
                        self.policy.stop(self.stage, turn)
                    for task in tuple(job.stage_tasks):
                        self.tasks.cancel(task)

            job.stop_stage = stop
            if job.abort.is_set():
                stop()
            job.boundary()
            return result

        return invoke

    def call(self, op, *, request_id=None, **args):
        with self.lock:
            if self.closed:
                raise ValueError("工作台正在关闭")
            validate(op, args)
            within(self.workspace, "VivianLive2D")
            if request_id is not None and len(slug(request_id)) > 44:
                raise ValueError("请求号最长 44 位")
            signature = json.dumps([op, args], sort_keys=True, allow_nan=False)
            if request_id is not None and slug(request_id) in self.cache:
                old, result = self.cache[request_id]
                if signature != old:
                    raise ValueError("请求编号已被占用")
                return result
            if op == "motion.train":
                self.motions.training_clips(args.get("clips", []))
                return dict(self.tasks.submit(op, args, request_id), ok=True, version=1)
            if op == "training.start" and not args.keys() - {"seed", "incremental"}:
                return dict(self.tasks.submit(op, args, request_id), ok=True, version=1)
            if op in FIELDS:
                self.studio.validate(op, args)
                return dict(self.tasks.submit(op, args, request_id), ok=True, version=1)
            result = dict(self.dispatch(op, args), ok=True, version=1)
            if request_id is not None:
                self.cache[request_id] = signature, result
                if len(self.cache) > 256:
                    self.cache.popitem(last=False)
            return result

    def dispatch(self, op, args):
        if op in AUTHORING:
            return self.author(op, args)
        if op == "api.help":
            return help_api()
        jobs = {
            "task.status": self.tasks.status,
            "task.cancel": self.tasks.cancel,
            "task.resume": self.tasks.resume,
            "task.list": self.tasks.list,
        }
        if op in jobs:
            return jobs[op](**args)
        if op == "training.history":
            return dict(active=self.brain.info, history=self.brain.history())
        if op == "training.activate" and set(args) == {"id"}:
            return self.brain.activate(args["id"])
        if op == "training.feedback" and self.policy.last:
            return self.brain.feedback(self.policy.last["input"], args["action"])
        if op == "training.mode" and args.get("mode") in ("network", "auto", "rules"):
            self.policy.mode = args["mode"]
            return dict(mode=self.policy.mode)
        if op == "training.infer":
            features = args.get("features") or self.policy.last.get("input")
            if not features:
                raise ValueError("请先触发一次动作，或传入 16 个特征")
            return dict(prediction=self.brain.predict(features))
        return self.control(op, args)

    def author(self, op: str, args: dict) -> dict:
        if op == "motion.library":
            return dict(self.motions.library(), paused=self.paused, submissions=self.drafts.submissions)
        if op == "motion.submissions":
            if not self.stage:
                raise ValueError("请先连接舞台")
            self.drafts.submissions = args["enabled"]
            if not self.drafts.submissions:
                self.drafts.change("clear")
            return dict(submissions=self.drafts.submissions)
        if op == "motion.read":
            return self.motions.asset(args["id"])
        if op == "motion.create":
            return self.motions.create(**args)
        if op == "motion.arrange":
            return self.motions.arrange(**args)
        if op == "motion.activate":
            return self.motions.select(args["id"])
        if op == "motion.pause":
            self.drafts.paused = self.paused = args["enabled"]
            self.drafts.change("clear")
            if self.follow:
                self.follow.reset()
            if self.stage:
                with self.stage.change:
                    self.stage.paused = self.paused
                    for lane in ("draft", "affect", "face"):
                        self.stage.attend(lane, "")
            return dict(paused=self.paused)
        if op == "motion.generate":
            clip = self.motions.generate(args["signal"], bounded(args.get("duration", 2.4), .6, 8))
            if not args.get("play"):
                return clip
        elif op == "motion.preview":
            check_curve(args["points"], args["duration"])
            clip = dict(args, opid=next(operations))
        elif op == "motion.execute":
            clip = dict(self.motions.compose(args["id"]), opid=next(operations))
        else:
            raise ValueError("未知编排操作")
        if not self.stage:
            raise ValueError("请先连接舞台")
        if self.status()["mouth_remaining_ms"]:
            raise ValueError("请等待口型播放结束后再试")
        gain = self.policy.calibrate(self.stage.profile["model"])["gain"]
        frames = as_frames(clip["points"], clip["duration"], gain)
        self.drafts.change("clear")
        self.policy.turn, self.policy.priority = "", 7
        self.policy.last = {}
        self.policy.recent.clear()
        packet = self.stage.publish(duration=clip["duration"], frames=frames, opid=clip["opid"])
        return dict(clip, **packet)

    def control(self, op, args):
        if op == "runtime.start":
            self._open()
        if op in ("model.load", "model.preview"):
            profile = self.studio.profile(args["character"], preview=op == "model.preview")
            self.drafts.change("clear")
            if not self.stage:
                self._start_stage(profile)
            else:
                if self.follow:
                    self.follow.reset()
                self.policy = Policy(self.brain, self.storage, self.motions)
                self.stage.load(profile)
            return self.status()
        if op in (
            "character.create",
            "character.list",
            "character.get",
            "layer.list",
            "layer.check",
            "layer.image",
            "layer.approve",
            "model.register",
            "physics.set",
            "character.configure",
        ):
            return self.studio.request(op, **args)
        if op == "runtime.stop":
            self._release()
        if op in ("state.get", "runtime.start", "runtime.stop"):
            return self.status()
        if op in ("model.inspect", "model.parameters"):
            profile = self.stage.profile if self.stage else fish()
            if op == "model.parameters":
                offset = args.get("offset", 0)
                return dict(total=len(profile["catalog"]), items=profile["catalog"][offset : offset + 64])
            return {k: v for k, v in profile.items() if k not in ("assets", "manifest", "catalog")}
        if self.stage:
            if op == "model.calibrate":
                return self.policy.calibrate(self.stage.profile["model"], **args)
            if op == "motion.stop":
                if not args.get("turn") or args["turn"] == self.drafts.turn:
                    self.drafts.change("clear")
                    if self.follow:
                        self.follow.reset()
                return self.policy.stop(self.stage, **args)
            if op == "speech.sync":
                return self.policy.speech(self.stage, **args)
            if op in ("motion.perform", "emotion.set"):
                return self.policy.play(self.stage, **args)
            if op == "pet.set":
                return self.request({"action": "pet", "enabled": args["enabled"]})
        raise ValueError("未知操作或舞台未启动")
