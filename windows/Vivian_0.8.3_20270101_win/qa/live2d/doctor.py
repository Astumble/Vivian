"""Check local-only dependencies and optionally export the redacted capability inventory."""

from pathlib import Path
import argparse
from collections import Counter
import json
import os
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / p) for p in ("app", "app/src")]
from native_app.live2d.profile import home, fish
from native_app.live2d.studio import PORTABLE
from native_app.live2d.stage import VENDORS
from native_app.live2d.learning import Brain
from native_app.live2d.contract import help_api

parser = argparse.ArgumentParser()
parser.add_argument("--export", action="store_true")
args = parser.parse_args()
try:
    avatar = fish()
except (ValueError, OSError, KeyError):
    sys.exit("大肥鱼的配置、档案或资源未通过读取检查，请核对本机鲸语设置")
portable = Path(os.environ.get("VIVIAN_LIVE2D_PORTABLE") or PORTABLE)
seed = Brain(ROOT / "app/native_app/live2d/seed")
checks = {
    "vendor": all((home() / "web/vendor" / name).is_file() for name in VENDORS),
    "portable": (portable / ".venv/Scripts/python.exe").is_file(),
    "core": (portable / "deps/cubism/live2dcubismcore.min.js").is_file(),
    "fixture": (portable / "work/cpu_test/ready.psd").is_file(),
    "weights": seed.predict([1] + [0] * 12 + [1, 1, 1]) is not None,
    "harness": (ROOT / "node_modules/@deepseek-ai/dsh-tools").is_dir(),
}
inventory = {k: v for k, v in avatar.items() if k not in ("assets", "manifest")}
inventory["owners"] = dict(Counter(p["owner"] for p in avatar["catalog"]))
output = dict(checks=checks, counts=avatar["counts"], owners=inventory["owners"], seed=seed.info.get("id"))
print(json.dumps(output, ensure_ascii=False, indent=2))
if args.export:
    folder = ROOT / "reports/live2d"
    folder.mkdir(exist_ok=True, parents=True)
    for name, data in (("doctor", output), ("capabilities", inventory), ("methods", help_api())):
        (folder / (name + ".json")).write_text(json.dumps(data, ensure_ascii=False, indent=2), "utf8")
sys.exit(0 if all(checks.values()) else 1)
