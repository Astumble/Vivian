"""Offline acceptance through the public trainer and the desktop's real TTS + ASR clients."""

import argparse
import hashlib
import json
from pathlib import Path
import re
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / p) for p in (".", "app", "app/src", "harness/python/sdk/src")]
from qa.gsv_training.fixtures import load_clips
from native_app.gsv_training import doctor, train  # noqa: E402 - isolated interpreter import path

AREA = ROOT / "reports/gsv_training"
RUNS = AREA / "runs"
LINES = ("请把测试窗口移到左边。", "今天的检查已经结束，可以休息了。")


def fixtures():
    rows = load_clips()
    for row in rows:
        if not Path(row["path"]).is_file() or row["text"] in LINES:
            raise ValueError("缺少独立测试素材")
    return rows


def summary(run):
    answer = {}
    for key, name in (("gpt", "voice.ckpt"), ("sovits", "voice.pth")):
        events = [
            json.loads(line)
            for line in (run / (key + ".jsonl")).read_text(encoding="utf8").splitlines()
        ]
        changes = events[-1]["changed_values"]
        losses = [e["loss"] for e in events if "loss" in e]
        assert losses and changes > 0 and events[-1]["steps"] == len(losses)
        weight = run / name
        with weight.open("rb") as f:
            digest = hashlib.file_digest(f, "sha256").hexdigest()
        answer[key] = dict(
            file=name,
            bytes=weight.stat().st_size,
            sha256=digest,
            changed=changes,
            losses=losses,
            clips=max(e.get("clips", 0) for e in events),
        )
    return answer


def inference(run):
    from native_app.interaction.audio import read_wav
    from native_app.interaction.models import LocalModels
    from native_app.interaction.quality import inspect_voice

    weights = summary(run)
    paths = {key: str(run / meta["file"]) for key, meta in weights.items()}
    out = Path(tempfile.mkdtemp(dir=run, prefix="readback-"))
    sample = fixtures()[0]
    evidence = {"training": weights, "trial": []}
    client = LocalModels(out)
    try:
        for i, text in enumerate(LINES):
            dest = out / f"sample-{i + 1}.wav"
            started = time.monotonic()
            client.synthesize(text, sample, dest, weights=paths)
            generation = time.monotonic() - started
            rate, wave = read_wav(dest)
            assert rate == 32000 and abs(wave).max() > 0.02 and len(wave) > 0.5 * rate
            transcript = client.transcribe(dest)
            assert transcript, "无法回读生成语音"
            quality = inspect_voice(dest, text, transcript, sample["path"])
            mismatch = inspect_voice(dest, "明天不允许保存任何文件。", transcript, sample["path"])
            assert mismatch["status"] != "pass"
            trial = dict(
                text=text,
                audio=dest.name,
                seconds_synth=round(generation, 3),
                rate=rate,
                result=quality,
                wrong_text=mismatch["status"],
            )
            evidence["trial"].append(trial)
            print(json.dumps(trial, ensure_ascii=False), flush=True)
    finally:
        client.close()
        (out / "report.json").write_text(
            json.dumps(evidence, ensure_ascii=False, indent=2), encoding="utf8"
        )
        print(out / "report.json")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("operation", choices=("doctor", "train", "infer"))
    parser.add_argument("--clips", type=int, default=3, choices=range(2, 9))
    parser.add_argument("--epochs", type=int, default=1)
    parser.add_argument("--run")
    args = parser.parse_args()
    if args.operation == "doctor":
        info = doctor()
        print(json.dumps(info, ensure_ascii=False))
        if not info["ok"]:
            return 1
        print("测试语音", len(fixtures()))
        return 0
    if args.operation == "train":
        result = train(
            RUNS,
            fixtures()[: args.clips],
            gpt_epochs=args.epochs,
            sovits_epochs=args.epochs,
            progress=lambda v: print(v, flush=True),
        )
        run = Path(result["gpt"]).parent
        print(summary(run))
        print("本轮编号", run.name)
    else:
        if not args.run or not re.fullmatch(r"fit-[a-z0-9_]+", args.run):
            parser.error("请用 --run 指定本机刚训练的编号")
        run = (RUNS / args.run).resolve(strict=True)
        if run.parent != RUNS.resolve() or any(
            (run / f).is_symlink() for f in ("voice.ckpt", "voice.pth")
        ):
            raise ValueError("无效的实验路径")
        inference(run)


if __name__ == "__main__":
    raise SystemExit(main())
