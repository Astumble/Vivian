"""Executed by the read-only portable Python, with a clean environment and fixed imports."""

import json
import os
from pathlib import Path
import sys

PORTABLE, OUT = map(Path, sys.argv[1:])
sys.path.insert(0, str(PORTABLE / "skill/easyvtuber-live2d/scripts"))
import numpy as np
from PIL import Image
from psd_packager import PSDLayer, read_psd_layers, write_package

Image.MAX_IMAGE_PIXELS = 16777216


def read(path):
    return json.loads(Path(path).read_text("utf-8-sig"))


def save(path, data):
    Path(path).write_text(json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False), "utf8")


def progress(n, title):
    temp = OUT / "progress.tmp"
    temp.write_text(f"{n} {title}", "utf8")
    temp.replace(OUT / "progress.txt")


def image(path):
    with Image.open(path, formats=["PNG", "JPEG"]) as im:
        if max(im.size) > 4096:
            raise ValueError("canvas too large")
        return im.convert("RGBA")


def layer(im, role, group=None, visible=True, clip=None):
    return dict(role=role, group=group or role, visible=visible, clip=clip, pixels=im)


def imported(job):
    source = Path(job["source"])
    if source.suffix.lower() != ".psd":
        return [layer(image(source), "portrait")]
    from psd_tools import PSDImage

    psd = PSDImage.open(source)
    if max(psd.size) > 4096 or len(psd) > 160 or psd.width * psd.height * len(psd) > 180000000:
        raise ValueError("PSD too large")
    if any(item.is_group() for item in psd):
        raise ValueError("export as flat pixel layers first")
    layers, _ = read_psd_layers(str(source))
    metas = read(job["manifest"])["layers"] if job.get("manifest") else []
    refs = {row["name"]: i for i, row in enumerate(metas)}
    items = []
    for i, entry in enumerate(layers):
        meta = metas[i] if metas else {}
        if metas and entry.name != meta["name"]:
            raise ValueError("PSD layer order mismatch")
        role = meta.get(
            "role", entry.name if entry.name.isidentifier() and entry.name.isascii() else "layer_" + str(i)
        )
        item = layer(
            Image.fromarray(entry.rgba), role, meta.get("group"), entry.visible, refs.get(meta.get("clip_to"))
        )
        item["name"] = entry.name
        items.append(item)
    return items


def restore(folder):
    rows = read(folder / "layers.json")["layers"]
    for i, row in enumerate(rows):
        row["pixels"] = image(folder / f"{i}.png")
    return rows


def edit(items, job):
    args, op = job["args"], job["op"]
    if op == "layer.create":
        items.append(
            layer(
                image(job["source"]),
                args["role"],
                args.get("group"),
                args.get("visible", True),
                args.get("clip"),
            )
        )
        return
    i = args["index"]
    if not 0 <= i < len(items):
        raise ValueError("bad index")
    row = items[i]
    im = row["pixels"]
    if op == "layer.redo":
        row["pixels"] = (
            image(job["source"]) if job.get("source") else image(Path(job["base"]) / f"original-{i}.png")
        )
    elif op == "layer.split":
        x, y, r, b = args["box"]
        if not 0 <= x < r <= im.width or not 0 <= y < b <= im.height:
            raise ValueError("bad selection")
        part = Image.new("RGBA", im.size)
        part.paste(im.crop((x, y, r, b)), (x, y))
        im.paste((0, 0, 0, 0), (x, y, r, b))
        items.append(layer(part, args["role"]))
    else:
        row.update({k: args[k] for k in ("role", "group", "visible", "clip") if k in args})
        im.putalpha(im.getchannel("A").point(lambda a: int(a * args.get("opacity", 1))))
        shifted = Image.new("RGBA", im.size)
        shifted.paste(im, (args.get("dx", 0), args.get("dy", 0)))
        row["pixels"] = shifted
        if "position" in args:
            order = list(range(len(items)))
            order.insert(args["position"], order.pop(i))
            items.insert(args["position"], items.pop(i))
            for entry in items:
                if entry.get("clip") is not None:
                    entry["clip"] = order.index(entry["clip"])


def export(job):
    progress(12, "read")
    rows = restore(Path(job["base"])) if job.get("base") else []
    if job["op"] in ("layer.import", "layer.generate"):
        rows = imported(job)
    else:
        if job["args"].get("clip") == -1:
            job["args"]["clip"] = None
        for i, row in enumerate(rows):
            row["original"] = Path(job["base"]) / f"original-{i}.png"
        edit(rows, job)
    if not 0 < len(rows) <= 160:
        raise ValueError("invalid layer count")
    progress(42, "layers")
    size = rows[0]["pixels"].size
    full = Image.new("RGBA", size)
    for i, row in enumerate(rows):
        im = row.pop("pixels")
        if im.size != size:
            raise ValueError("all layers must match the canvas")
        row["name"] = row.get("name", f"Part{i}")
        row["bbox"] = im.getchannel("A").getbbox()
        im.save(OUT / f"{i}.png")
        src = row.pop("original", None)
        (OUT / f"original-{i}.png").write_bytes((src or OUT / f"{i}.png").read_bytes())
        if row["visible"]:
            full.alpha_composite(im)
    full.save(OUT / "composite.png")
    save(OUT / "layers.json", dict(layers=rows, size=size))
    return dict(count=len(rows), size=size, review="required")


def bind(job):
    progress(16, "package")
    rows = restore(Path(job["base"]))
    layers, metadata = [], []
    for row in rows:
        clip = row.get("clip")
        layers.append(
            PSDLayer(row["name"], np.array(row["pixels"]), visible=row["visible"], clipping=clip is not None)
        )
        metadata.append(
            dict(
                role=row["role"],
                group=row["group"],
                source="local",
                clip_to=rows[clip]["name"] if clip is not None else None,
            )
        )
    pkg = write_package(str(OUT), "source", layers, metadata, tier=job["tier"])
    progress(27, "check")
    from p1_qc_gate import run_qc_gate

    qc = run_qc_gate(pkg["psd"], pkg["manifest"], pkg["composite"], str(OUT / "checks"), export_400=False)
    save(OUT / "quality.json", dict(passed=bool(qc["pass"]), errors=qc["all_errors"]))
    if not qc["pass"]:
        raise ValueError(qc["all_errors"])
    progress(38, "rig")
    from p2_distill_cli import run_p2_distill

    mode = job["args"].get("mode", "analytic")
    rig = OUT / "rig.json"
    bundle = run_p2_distill(pkg["psd"], pkg["manifest"], str(rig), mode=mode, tha4_root=os.environ["THA4_ROOT"])
    if mode == "tha4":
        from postfit import fit

        cfg = dict(
            source_sha256=bundle["geometry"]["source_sha256"],
            shoulder_extrapolate=True,
            spatial_regularize=True,
            match_tangents=True,
            mouth_open_floor=True,
        )
        save(OUT / "calibrated.json", fit(rig, cfg))
    return OUT


def build(job):
    mode = job["args"].get("mode", "analytic")
    base = Path(job["binding"]) if job.get("binding") else bind(job)
    result = dict(mode=mode, preview=True, review="required", physics=job["physics"])
    if job["op"] == "model.bind":
        return result
    progress(66, "compile")
    from p3_compiler import run_p3_compile, ALL_MODEL_PARAMS
    from p3_verifier import verify_model_dir

    rig = base / ("rig.json" if mode == "analytic" else "calibrated.json")
    report = run_p3_compile(
        str(base / "source.psd"),
        str(base / "layers_manifest_source.json"),
        str(OUT / "output"),
        "Preview",
        rig_path=str(rig),
        emit_transbrow="no",
    )["standard"]
    folder = Path(report["model_dir"])
    progress(86, "verify")
    audit = verify_model_dir(str(folder))
    save(OUT / "verification.json", audit)
    if not audit.get("pass") or not report["physics_verification"]["all_pass"]:
        raise ValueError("model verification failed")
    entry = folder / ("Preview.model3.json" if job["physics"] else "Preview_nophys.model3.json")
    params = [dict(id=id, min=lo, max=hi, default=d) for id, lo, hi, d, _ in ALL_MODEL_PARAMS]
    direct = [
        p["id"]
        for p in params
        if p["id"].startswith(
            ("ParamAngle", "ParamBodyAngle", "ParamEye", "ParamMouth", "ParamBreath", "ParamBrow")
        )
    ]
    save(
        OUT / "model.json",
        dict(entry=entry.relative_to(OUT).as_posix(), params=params, direct=direct, mode=mode),
    )
    return dict(
        result,
        bytes=report["moc3_bytes"],
        meshes=report["meshes_count"],
        deformers=report["deformers_count"],
        physics_pass=report["physics_verification"]["all_pass"],
        verification=audit.get("pass", audit.get("all_pass")),
    )


if __name__ == "__main__":
    request = read(OUT / "request.json")
    save(OUT / "result.json", build(request) if request["op"].startswith("model.") else export(request))
