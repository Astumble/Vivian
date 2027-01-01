"""Train or re-evaluate the local MLP with no network access."""

import argparse
from pathlib import Path
import sys
import json

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "app"), str(ROOT / "app/src")]
from native_app.live2d.learning import Brain, examples

parser = argparse.ArgumentParser()
parser.add_argument("--root", type=Path, default=ROOT / "reports/live2d/training")
parser.add_argument("--seed", type=int, default=31)
parser.add_argument("--incremental", action="store_true")
parser.add_argument("--infer", action="store_true")
args = parser.parse_args()
brain = Brain(args.root)
if not args.infer:
    print(json.dumps(brain.train(args.seed, args.incremental), ensure_ascii=False))
x = examples("test")["x"][1].tolist()
print(json.dumps(dict(input=x, output=brain.predict(x)), ensure_ascii=False))
