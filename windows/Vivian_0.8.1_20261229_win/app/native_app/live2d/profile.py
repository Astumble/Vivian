"""Read the installed avatar without modifying its configuration or redistributing assets."""

import json
import os
import re
from pathlib import Path
from native_app.jingyu import DEFAULT_HOME


def read(path):
    return json.loads(path.read_text("utf-8-sig"))


def save(path, obj):
    path.parent.mkdir(exist_ok=True, parents=True)
    from uuid import uuid4

    temp = path.with_suffix("." + uuid4().hex + ".tmp")
    with temp.open("x", encoding="utf8") as out:
        json.dump(obj, out, ensure_ascii=False, allow_nan=False, indent=2)
    temp.replace(path)


def slug(value):
    if (
        not isinstance(value, str)
        or not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_-]{0,47}", value)
        or os.path.isreserved(value)
    ):
        raise ValueError("标识只允许 1–48 位英文、数字、短横线或下划线")
    return value


def within(base, relative):
    if not isinstance(relative, str) or not relative or ":" in relative or relative.startswith(("/", "\\")):
        raise ValueError("需要相对路径")
    parts = relative.replace("\\", "/").split("/")
    if base.is_symlink() or base.is_junction() or base.resolve() != base.absolute():
        raise ValueError("资源目录不能包含链接")
    path = base.resolve()
    for part in parts:
        if not part or part.startswith(".") or os.path.isreserved(part):
            raise ValueError("无效的资源名称")
        path /= part
        if path.is_symlink() or path.is_junction():
            raise ValueError("不能使用链接")
    if not path.resolve().is_relative_to(base.resolve()) or (path.is_file() and path.stat().st_nlink > 1):
        raise ValueError("资源不在允许范围")
    return path


def home():
    return Path(os.environ.get("FUSION_JINGYU_HOME") or DEFAULT_HOME)


def fish():
    root = Path((home() / ".local/model-path.txt").read_text("utf-8-sig").strip())
    data = read(home() / "web/data/model-profile.json")
    profile = inspect(
        "fish",
        root / "大肥鱼.model3.json",
        data["allParameters"],
        {item["id"] for item in data["parameters"]} - set(data["physicsOutputIds"]),
    )
    profile["unsupported"] = data["unsupported"]
    for row in profile["catalog"]:
        row["owner"] = data["controlCatalog"][row["id"]]["owner"]
    profile["gestures"] = list(data["gestures"])
    return profile


def inspect(model, file, parameters, allowed):
    root = file.parent
    refs = read(file)["FileReferences"]
    if (
        not refs["Moc"].endswith(".moc3")
        or not all(name.endswith(".png") for name in refs["Textures"])
        or refs.get("Physics")
        and not refs["Physics"].endswith(".physics3.json")
    ):
        raise ValueError("模型资源扩展名无效")
    assets = {name: within(root, name) for name in [refs["Moc"], *refs["Textures"]]}
    physics = []
    if refs.get("Physics"):
        physics_file = within(root, refs["Physics"])
        assets[refs["Physics"]] = physics_file
        physics = read(physics_file)["PhysicsSettings"]
    if not all(p.is_file() for p in assets.values()):
        raise ValueError("模型引用的资源缺失")
    motions = sorted(p.name.split(".motion3")[0] for p in root.glob("Animation/*.motion3.json"))
    expressions = sorted(p.name.split(".exp3")[0] for p in root.glob("Exp3/*.exp3.json"))
    ranges = {p["id"]: [p["min"], p["max"], p["default"]] for p in parameters if p["id"] in allowed}
    counts = dict(
        parameters=len(parameters),
        direct=len(ranges),
        motions=len(motions),
        expressions=len(expressions),
        physics=len(physics),
    )
    catalog = [dict(p, direct=p["id"] in ranges) for p in parameters]
    return dict(
        model=model,
        counts=counts,
        ranges=ranges,
        motions=motions,
        expressions=expressions,
        catalog=catalog,
        assets=assets,
        manifest={
            "Version": 3,
            "FileReferences": {k: v for k, v in refs.items() if k in {"Moc", "Textures", "Physics"}},
        },
        missing=[
            key
            for key in ("ParamMouthOpenY", "ParamBreath", "ParamEyeBallX", "ParamEyeLOpen", "ParamEyeROpen")
            if key not in ranges
        ],
    )
