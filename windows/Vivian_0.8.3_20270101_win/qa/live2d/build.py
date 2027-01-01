"""Drive local artwork through the same public operations as the console and agent."""

from pathlib import Path
import argparse
import json
import shutil
import sys
import time

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / p) for p in ("app", "app/src")]
from native_app.live2d.room import Room
from native_app.live2d.studio import PORTABLE

parser = argparse.ArgumentParser()
parser.add_argument("--name", default=time.strftime("build-%Y%m%d-%H%M%S"))
parser.add_argument("--rebind", action="store_true")
parser.add_argument("--from-png", action="store_true")
args = parser.parse_args()
folder = ROOT / "reports/live2d" / args.name
work = folder / "workspace"
work.mkdir(parents=True, exist_ok=True)
room = Room(work)


def call(op, character="sample", **args):
    result = room.call(op, character=character, **args)
    while result.get("status") in ("queued", "running"):
        time.sleep(0.25)
        result = room.call("task.status", task=result["task"])
    with (folder / "build.jsonl").open("a", encoding="utf8") as out:
        print(json.dumps(dict(op=op, args=args, result=result), ensure_ascii=False), file=out)
    print(op, result.get("status", "ok"), result.get("result", {}), flush=True)
    if result.get("task") and result["status"] != "done":
        raise RuntimeError(result)
    return result


def assemble_png():
    source = ROOT / "reports/live2d/assembly/workspace/VivianLive2D/characters/sample"
    project = json.loads((source / "project.json").read_text("utf8"))
    revision = source / project["revision"]
    layers = json.loads((revision / "layers.json").read_text("utf8"))["layers"]
    for i, layer in enumerate(layers):
        filename = f"part-{i}.png"
        shutil.copyfile(revision / f"{i}.png", work / filename)
        fields = {k: layer[k] for k in ("role", "group", "visible", "clip") if layer.get(k) is not None}
        result = call("layer.create", source=filename, **fields)
        assert result["result"]["count"] == i + 1


try:
    if args.from_png and "sample" in room.call("character.list")["characters"]:
        raise ValueError("逐层搭建需要新目录")
    if "sample" not in room.call("character.list")["characters"]:
        call("character.create")
        if args.from_png:
            assemble_png()
        else:
            call("layer.generate", backend="fixture")
        call("layer.edit", index=0, opacity=0.75)
        call("layer.redo", index=0)
    layers = call("layer.check")
    assert len(layers["layers"]) == 41 and not layers["missing"]
    call("physics.set", enabled=True)
    call("model.bind")
    if args.rebind:
        second = call("model.bind")
        revision = second["result"]["revision"]
        assert (work / "VivianLive2D/characters/sample" / revision / "rig.json").is_file()
    result = call("model.build")["result"]
    assert result["bytes"] > 0 and result["physics_pass"]
    call("model.preview")
    call("model.register")
    call("model.load")
    assert room.call("model.inspect")["preview"]
    room.call("runtime.stop")
    if "drawing" not in room.call("character.list")["characters"]:
        shutil.copyfile(PORTABLE / "work/cpu_test/ready_closed_mouth_composite.png", work / "drawing.png")
        call("character.create", "drawing")
        call("layer.import", "drawing", source="drawing.png")
        call("layer.split", "drawing", index=0, role="face_base", box=[180, 102, 330, 258])
        call("layer.create", "drawing", role="back_hair", source="drawing.png", visible=False)
        assert len(call("layer.list", "drawing")["layers"]) == 3
finally:
    room.close()
