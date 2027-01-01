"""Local, revisioned project assets. Workers only see vetted inputs and new output folders."""

import os
from pathlib import Path
import subprocess
from threading import RLock
from uuid import uuid4

from .jobs import Pending, Cancelled
from .profile import read, save, slug, within, inspect, fish

PORTABLE = Path(__file__).resolve().parents[3] / "tools" / "EasyVtuberLive2D-portable"
FIELDS = {
    "layer.generate": {"backend", "source"},
    "layer.import": {"source"},
    "layer.split": {"index", "role", "box"},
    "layer.create": {"role", "source", "group", "clip", "visible"},
    "layer.edit": {"index", "role", "group", "opacity", "dx", "dy", "visible", "clip", "position"},
    "layer.redo": {"index", "source"},
    "model.bind": {"mode"},
    "model.build": {"mode"},
}
REQUIRED = {
    "face_base",
    "eye_white_L",
    "eye_white_R",
    "iris_L",
    "iris_R",
    "mouth_closed",
    "mouth_mask",
    "mouth_inner",
    "mouth_upper_lip",
    "mouth_lower_lip",
    "brow_L",
    "brow_R",
    "front_hair",
    "back_hair",
}


class Studio:
    def __init__(self, workspace, root, layer_provider=None):
        self.workspace, self.root = workspace, root
        self.layer_provider = layer_provider
        self.lock = RLock()
        self.portable = Path(os.environ.get("VIVIAN_LIVE2D_PORTABLE") or PORTABLE)

    def folder(self, name):
        if slug(name).lower() == "fish":
            raise ValueError("内置角色只读")
        return within(self.root, "characters/" + name)

    def file(self, name):
        return within(self.folder(name), "project.json")

    def project(self, name):
        file = self.file(name)
        if not file.is_file():
            raise ValueError("请先创建角色")
        return read(file)

    def revision(self, name, rev):
        return within(self.folder(name), slug(rev))

    def source(self, path):
        target = within(self.workspace, path)
        if (
            target.suffix.lower() not in (".png", ".psd", ".jpg", ".jpeg")
            or target.is_relative_to(self.root)
            or len(path) > 220
        ):
            raise ValueError("仅接受工作区内的 PNG、JPG 或 PSD")
        if target.is_file() and target.stat().st_size > 200 * 1024**2:
            raise ValueError("素材过大")
        return target

    def validate(self, op, args):
        if args.keys() - (FIELDS[op] | {"character"}):
            raise ValueError("不支持的制模参数")
        project = self.project(args["character"])
        if "source" in args:
            self.source(args["source"])
        if op in ("layer.import", "layer.create") and "source" not in args:
            raise ValueError("请提供项目相对路径")
        if args.get("mode", "analytic") not in ("analytic", "tha4"):
            raise ValueError("未知绑定方式")
        if args.get("backend", "external") not in ("external", "fixture"):
            raise ValueError("未知图层后端")
        for k in ("role", "group"):
            if k in args:
                slug(args[k])
        for key in ("index", "position", "clip", "dx", "dy"):
            if key in args and (type(args[key]) is not int or not -4096 <= args[key] <= 4096):
                raise ValueError("图层索引或位置无效")
        if {"position", "clip", "index"} & args.keys():
            count = len(self.layers(project)["layers"])
            if any(not 0 <= args[key] < count for key in ("index", "position") if key in args):
                raise ValueError("图层索引或排序位置超出范围")
            if "clip" in args and (not -1 <= args["clip"] < count or args["clip"] == args.get("index")):
                raise ValueError("请指定其他图层作为遮罩，或使用 -1 移除遮罩")
        if "visible" in args and type(args["visible"]) is not bool:
            raise ValueError("显示状态无效")
        if "opacity" in args and (type(args["opacity"]) not in (int, float) or not 0 <= args["opacity"] <= 1):
            raise ValueError("透明度无效")

    def request(self, op, character=None, **data):
        with self.lock:
            if op == "character.list":
                items = [p.parent.name for p in within(self.root, "characters").glob("*/project.json")]
                return dict(characters=["fish", *sorted(items)])
            file = self.file(character)
            if op == "character.create":
                if file.parent.exists():
                    raise ValueError("角色已存在")
                save(
                    file, dict(name=character, revision="", physics=True, tier="fullbody", built="", library="")
                )
            obj = self.project(character)
            if op == "physics.set" and type(data.get("enabled")) is bool:
                obj.update(physics=data["enabled"], built="", binding="")
                save(file, obj)
            elif op == "character.configure" and data.get("tier") in ("head", "fullbody"):
                obj.update(tier=data["tier"], built="", binding="")
                save(file, obj)
            elif op == "model.register" and obj.get("built"):
                obj["library"] = obj["built"]
                save(file, obj)
            elif op == "layer.approve" and obj["revision"] and data.get("revision") == obj["revision"]:
                obj["approved"] = obj["revision"]
                save(file, obj)
            elif op == "layer.image" and obj["revision"]:
                return self.thumbnail(obj, data.get("index"))
            elif op in ("layer.list", "layer.check"):
                return self.layers(obj)
            elif op not in ("character.create", "character.get"):
                raise ValueError("操作无效或需要先编译")
            return obj

    def thumbnail(self, obj, index):
        import base64
        from PySide6.QtCore import QBuffer, QIODevice, Qt
        from PySide6.QtGui import QImage

        folder = self.revision(obj["name"], obj["revision"])
        if index is not None and (type(index) is not int or not 0 <= index < 160):
            raise ValueError("请选择图层")
        file = within(folder, "composite.png" if index is None else str(index) + ".png")
        im = QImage(str(file))
        if im.isNull():
            raise ValueError("图像不可用")
        buf = QBuffer()
        buf.open(QIODevice.WriteOnly)
        im.scaled(480, 480, Qt.KeepAspectRatio, Qt.SmoothTransformation).save(buf, "PNG")
        return dict(image="data:image/png;base64," + base64.b64encode(buf.data()).decode())

    def layers(self, obj):
        if not obj["revision"]:
            return dict(layers=[], missing=sorted(REQUIRED), revision="")
        folder = self.revision(obj["name"], obj["revision"])
        layers = read(within(folder, "layers.json"))["layers"]
        missing = sorted(REQUIRED - {layer["role"] for layer in layers})
        return dict(
            layers=layers,
            missing=missing,
            revision=obj["revision"],
            review="required",
            empty=[i for i, layer in enumerate(layers) if not layer["bbox"]],
        )

    def profile(self, character, preview=False):
        if character == "fish":
            return fish()
        obj = self.project(character)
        version = obj["built" if preview else "library"]
        if not version:
            raise ValueError("请先编译预览或将预览版入库")
        folder = self.revision(character, version)
        meta = read(within(folder, "model.json"))
        return dict(
            inspect(character, within(folder, meta["entry"]), meta["params"], set(meta["direct"])),
            preview=True,
            revision=version,
            review="required",
            mode=meta["mode"],
        )

    def prepare(self, op, args, obj, cancel):
        name = obj["name"]
        payload = dict(op=op, args=args, physics=obj["physics"], tier=obj["tier"])
        if op == "layer.generate" and args.get("backend") == "fixture":
            fixture = self.portable / "work/cpu_test"
            payload.update(
                source=str(fixture / "ready.psd"), manifest=str(fixture / "layers_manifest_ready.json")
            )
        elif "source" in args or op == "layer.generate":
            path = args.get("source", "Live2DInbox/" + name + ".psd")
            if op == "layer.generate" and self.layer_provider:
                path = self.layer_provider(name, path, cancel)
                if cancel.is_set():
                    raise Cancelled()
                if path is None:
                    raise Pending("图层提供方尚未返回素材，可稍后恢复")
            source = self.source(path)
            if not source.is_file():
                raise Pending("待补素材 · 请将素材放入指定项目路径后恢复作业")
            payload.update(source=str(source))
        if op == "layer.generate" and args.get("backend", "external") == "external":
            payload.update(provider="host" if self.layer_provider else "project-inbox")
        if obj["revision"] and op not in ("layer.generate", "layer.import"):
            folder = self.revision(name, obj["revision"])
            for path in folder.iterdir():
                within(folder, path.name)
            payload["base"] = str(folder)
        if op.startswith("model."):
            checks = self.layers(obj)
            if checks["missing"] or checks["empty"]:
                raise Pending("需补齐缺失或空图层，请查看图层检查")
            if args.get("mode") == "tha4" and obj.get("approved") != obj["revision"]:
                raise Pending("教师绑定需要用户在交互页审核当前版本")
            if op == "model.build" and obj.get("binding") and obj.get("mode") == args.get("mode", "analytic"):
                bundle = self.revision(name, obj["binding"])
                for file in ("source.psd", "layers_manifest_source.json", "rig.json", "calibrated.json"):
                    within(bundle, file)
                payload["binding"] = str(bundle)
        return payload

    def run(self, row, progress, cancel):
        args, op = row["args"], row["op"]
        self.validate(op, args)
        name = args["character"]
        obj = self.project(name)
        payload = self.prepare(op, args, obj, cancel)
        rev = "r" + uuid4().hex[:16]
        folder = self.revision(name, rev)
        folder.mkdir()
        save(folder / "request.json", payload)
        progress(5)
        self.invoke(folder, progress, cancel)
        result = read(folder / "result.json")
        progress(97)
        with self.lock:
            current = self.project(name)
            if current != obj:
                raise Pending("制模设置已变化，请重新执行")
            if op.startswith("layer."):
                obj.update(revision=rev, built="", binding="", approved="")
            elif op == "model.bind":
                obj.update(binding=rev, mode=result["mode"], built="")
            else:
                obj.update(built=rev, mode=result["mode"])
                if not payload.get("binding"):
                    obj["binding"] = rev
            save(self.file(name), obj)
        return dict(result, revision=rev)

    def invoke(self, folder, progress, cancel):
        worker = Path(__file__).with_name("worker.py")
        python = self.portable / ".venv/Scripts/python.exe"
        if not python.is_file():
            raise Pending("缺少制模便携环境")
        safe = {"SYSTEMROOT", "WINDIR", "TEMP", "TMP", "PATH", "PROGRAMFILES", "SYSTEMDRIVE", "COMSPEC"}
        env = {k: v for k, v in os.environ.items() if k.upper() in safe}
        env.update(
            CUBISM_CORE=str(self.portable / "deps/cubism/live2dcubismcore.min.js"),
            THA4_ROOT=str(self.portable / "deps/tha4"),
            OMP_NUM_THREADS="4",
        )
        cmd = [str(python), "-I", "-B", "-X", "utf8", str(worker), str(self.portable), str(folder)]
        with (folder / "worker.log").open("xb") as log:
            proc = subprocess.Popen(
                cmd,
                cwd=worker.parent,
                env=env,
                stdin=subprocess.DEVNULL,
                stdout=log,
                stderr=log,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            try:
                last = ""
                while proc.poll() is None:
                    if cancel.wait(0.15):
                        raise Cancelled()
                    f = folder / "progress.txt"
                    if f.exists() and (step := f.read_text("utf8")) and step != last:
                        last = step
                        progress(int(step.split()[0]), step)
            finally:
                if proc.poll() is None:
                    proc.terminate()
                    proc.wait()
        if proc.returncode:
            raise Pending("素材或绑定检查未通过，请检查角色目录 " + folder.name + " 的 worker.log")
