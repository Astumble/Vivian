"""Build a data-only VivianAgent page wheel with the standard library."""
import argparse
import base64
import hashlib
import json
from pathlib import Path
import sys
from zipfile import ZipFile, ZIP_DEFLATED

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from native_app.plugin_registry import validate

EXAMPLE = {"api": 1, "id": "study-clock", "name": "学习时钟", "version": "1.0.0",
           "widgets": ["timer", "counter"], "minutes": 25}


def build(folder, raw):
    page = validate(raw)
    if not page["widgets"]:
        raise ValueError("页面至少需要一个组件")
    name = "vivianagent-page-" + page["id"]
    version = page["version"]
    stem = f"{name.replace('-', '_')}-{version}"
    info = stem + ".dist-info/"
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / (stem + "-py3-none-any.whl")
    files = {
        "METADATA": f"Metadata-Version: 2.1\nName: {name}\nVersion: {version}\n\n",
        "WHEEL": "Wheel-Version: 1.0\nGenerator: VivianAgent\nRoot-Is-Purelib: true\nTag: py3-none-any\n",
        "vivianagent_page.json": json.dumps(page, ensure_ascii=False),
    }
    rows = []
    with ZipFile(target, "x", ZIP_DEFLATED) as wheel:
        for leaf, text in files.items():
            data = text.encode("utf8")
            digest = base64.urlsafe_b64encode(hashlib.sha256(data).digest()).decode().rstrip("=")
            wheel.writestr(info + leaf, data)
            rows.append(f"{info}{leaf},sha256={digest},{len(data)}")
        wheel.writestr(info + "RECORD", "\n".join([*rows, info + "RECORD,,", ""]))
    return target


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, help="Use a custom JSON file instead of the example")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    manifest = json.loads(args.manifest.read_text("utf8")) if args.manifest else EXAMPLE
    print(build(args.out, manifest))
