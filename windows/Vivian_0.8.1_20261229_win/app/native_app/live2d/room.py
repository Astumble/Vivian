"""Version 1 host API shared between the Qt panel, workflow and approved tools."""

import json
import time
from collections import OrderedDict
from pathlib import Path

from native_app import companion
from .learning import Brain
from .policy import Policy
from .profile import fish, slug, within
from .stage import Stage
from .jobs import Tasks
from .studio import Studio, FIELDS
from .contract import validate, help_api, LOCAL_ONLY


class Room(companion.Companion):
    def __init__(self, workspace, *, layer_provider=None):
        super().__init__()
        self.workspace = Path(workspace).resolve()
        self.storage = within(self.workspace, "VivianLive2D")
        self.stage = None
        self.cache = OrderedDict()
        self.brain = Brain(within(self.storage, "training"), bundled=True)
        self.policy = Policy(self.brain, self.storage)
        self.tasks = Tasks(self.storage, self.work)
        self.studio = Studio(self.workspace, self.storage, layer_provider)

    def work(self, row, progress, cancel):
        if row["op"] == "training.start":
            return self.brain.train(progress=progress, checkpoint=row["task"], **row["args"])
        return self.studio.run(row, progress, cancel)

    def suspend(self):
        self.tasks.stop()
        super().suspend()

    def close(self):
        super().close()
        self.tasks.close()

    def _open(self):
        if not self.stage:
            self.stage = Stage(fish())
            self.port = companion.STAGE_PORT = self.stage.port
            companion.STAGE_KEY = self.stage.key.encode()

    def _release(self):
        if self.stage:
            self.stage.close()
            self.stage = None
            companion.STAGE_KEY = b""
            self.policy = Policy(self.brain, self.storage)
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
            ready=any(c.get("frames", 0) > 0 for c in clients.values()),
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
        return super().request(payload)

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

    def control(self, op, args):
        if op == "runtime.start":
            self._open()
        if op in ("model.load", "model.preview"):
            profile = self.studio.profile(args["character"], preview=op == "model.preview")
            if not self.stage:
                self.stage = Stage(profile)
                self.port = companion.STAGE_PORT = self.stage.port
                companion.STAGE_KEY = self.stage.key.encode()
            else:
                self.policy = Policy(self.brain, self.storage)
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
                return self.policy.stop(self.stage, **args)
            if op == "speech.sync":
                return self.policy.speech(self.stage, **args)
            if op in ("motion.perform", "emotion.set"):
                return self.policy.play(self.stage, **args)
            if op == "pet.set":
                return self.request({"action": "pet", "enabled": args["enabled"]})
        raise ValueError("未知操作或舞台未启动")
