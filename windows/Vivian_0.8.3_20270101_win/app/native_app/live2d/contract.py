"""Host-facing v1 intent schema. A trailing '?' marks an optional field."""

import json
from .learning import ACTIONS, SCENES
from .profile import slug

METHODS = {
    "api.help": "",
    "runtime.start": "",
    "runtime.stop": "",
    "state.get": "",
    "pet.set": "enabled",
    "character.create": "character",
    "character.list": "",
    "character.get": "character",
    "character.configure": "character tier",
    "layer.generate": "character backend? source?",
    "layer.import": "character source",
    "layer.create": "character source role group? visible? clip?",
    "layer.split": "character index box role",
    "layer.edit": "character index role? opacity? dx? dy? position? group? visible? clip?",
    "layer.redo": "character index source?",
    "layer.list": "character",
    "layer.check": "character",
    "layer.image": "character index?",
    "layer.approve": "character revision",
    "physics.set": "character enabled",
    "model.bind": "character mode?",
    "model.build": "character mode?",
    "model.preview": "character",
    "model.register": "character",
    "model.load": "character",
    "model.inspect": "",
    "model.calibrate": "gain?",
    "model.parameters": "offset?",
    "emotion.set": "valence? scene? intensity? text? turn? busy?",
    "motion.perform": "scene? intensity? text? turn? busy? valence?",
    "motion.stop": "turn?",
    "speech.sync": "duration envelope scene? turn? played_at_ms?",
    "task.list": "",
    "task.status": "task",
    "task.cancel": "task",
    "task.resume": "task",
    "training.start": "seed? incremental?",
    "training.history": "",
    "training.feedback": "action",
    "training.activate": "id",
    "training.infer": "features?",
    "training.mode": "mode",
}
AUTHORING = {
    "motion.generate": "signal duration? play?",
    "motion.create": "title signal duration points",
    "motion.read": "id",
    "motion.library": "",
    "motion.preview": "points duration",
    "motion.arrange": "title items",
    "motion.execute": "id",
    "motion.train": "clips? seed?",
    "motion.activate": "id",
    "motion.pause": "enabled",
    "motion.submissions": "enabled",
}
METHODS.update(AUTHORING)
LOCAL_ONLY = {"layer.image", "layer.approve", *AUTHORING}


def help_api():
    return dict(
        methods={k: v for k, v in METHODS.items() if k not in LOCAL_ONLY},
        scenes=SCENES,
        actions=ACTIONS,
        optional="?",
        request_id="optional slug",
        units="duration seconds 0.2..60, envelope 2..1200 samples 0..1, played_at_ms Unix ms of envelope start, valence -1..1, intensity 0..1",
        binding=["analytic", "tha4"],
        strategy=["auto", "network", "rules"],
        backend=["fixture", "external"],
        source="relative workspace PNG, JPG or PSD",
        box="left top right bottom in pixels",
    )


def validate(op, args):
    if type(op) is not str or op not in METHODS:
        raise ValueError("未知 Live2D 操作")
    fields = METHODS[op].split()
    if args.keys() - {k.rstrip("?") for k in fields} or any(
        k not in args for k in fields if not k.endswith("?")
    ):
        raise ValueError("参数不匹配 · " + METHODS[op])
    if len(json.dumps(args, allow_nan=False)) > 48000:
        raise ValueError("请求过长")
    if "played_at_ms" in args and type(args["played_at_ms"]) is not int:
        raise ValueError("播放起点必须是本机 Unix 毫秒整数")
    for key in ("character", "task", "id", "revision", "group", "role"):
        if key in args:
            slug(args[key])
    for key in ("enabled", "incremental", "busy", "visible", "play"):
        if key in args and type(args[key]) is not bool:
            raise ValueError("开关必须为布尔值")
    if "seed" in args and (type(args["seed"]) is not int or not 0 <= args["seed"] < 2**31):
        raise ValueError("种子应为非负 31 位整数")
    if "box" in args:
        box = args["box"]
        if (
            not isinstance(box, list)
            or len(box) != 4
            or not all(type(v) is int and 0 <= v <= 4096 for v in box)
        ):
            raise ValueError("选区需要四个像素坐标")
    if "turn" in args and args["turn"] != "":
        slug(args["turn"])
    if "scene" in args and args["scene"] not in SCENES:
        raise ValueError("未知动作场景")
    if "offset" in args and (type(args["offset"]) is not int or args["offset"] < 0):
        raise ValueError("目录起始位置无效")
    if "features" in args:
        values = args["features"]
        if (
            not isinstance(values, list)
            or len(values) != 16
            or not all(type(v) in (int, float) and -1 <= v <= 1 for v in values)
        ):
            raise ValueError("需要 16 个归一化特征")
    if "index" in args and (type(args["index"]) is not int or not 0 <= args["index"] < 160):
        raise ValueError("无效图层索引")
