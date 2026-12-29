"""Build a standalone, silent review of the measured playback and rendered mouth traces."""

import argparse
from hashlib import sha256
import json
from pathlib import Path
import re

import numpy as np

BASE = Path(__file__).resolve().parents[2] / "reports/gsv_training"


def curve(run, title, context):
    folder = (BASE / run).resolve(strict=True)
    if folder.parent != BASE or not re.fullmatch(r"av-[a-z_0-9]+", run):
        raise ValueError("需要有效的实渲轮次")
    summary = json.loads((folder / "metrics.json").read_text(encoding="utf8"))
    assert summary["run"] == run and summary["finished"] and summary["renderer"] == "core"
    events = [
        json.loads(line)
        for line in (folder / "events.jsonl").read_text(encoding="utf8").splitlines()
    ]
    assert events[-1]["event"] == "done"
    rows = [r for r in events if r["event"] == "cycle"]
    assert summary["cycles"] == len(rows)
    weak = {r["index"]: r for r in summary["weak_alignment"]}
    plots = []
    digest = sha256()
    for seq, row in enumerate(rows):
        name = f"frames-{seq:02}.json"
        raw = (folder / name).read_bytes()
        digest.update(raw)
        data = json.loads(raw)
        assert data["index"] == row["index"] == seq
        if data["cancel"]:
            continue
        # Match the comparison window of av_check.correlate. Do not shift or
        # smooth either trace for display; only round coordinates for JSON.
        a, b = np.array(data["clocks"]), np.array(data["frames"])
        keep = b[(b[:, 0] > a[0, 0] + 0.1) & (b[:, 0] < a[-1, 0] - 0.07)]
        assert len(keep) == row["frames"]
        position = np.interp(keep[:, 0], a[:, 0], a[:, 1])
        coords = [
            [round(float(x) * 1000, 1), round(float(y), 4)] for x, y in zip(position, keep[:, 1])
        ]
        plots.append(
            dict(
                n=seq + 1,
                input=[*data["source"], 0.0],
                output=coords,
                ms=round(1000 * data["duration"], 2),
                lag=row["lag_ms"],
                r=row["correlation"],
                file=f"{run}/{name}",
                dispatch=row.get("dispatch_ms"),
                weak=weak.get(seq),
            )
        )
    assert digest.hexdigest() == summary["frames_sha256"]
    assert len(plots) == summary["absolute_lag_ms"]["count"]
    assert all(p["ms"] > 0 and len(p["output"]) >= 12 for p in plots)
    return dict(
        title=title,
        context=context,
        plots=plots,
        run=run,
        cycles=summary["cycles"],
        duration=summary["duration"],
        lag=summary["absolute_lag_ms"],
        start=summary["first_ms"],
        stop=summary["stop_ms"],
        closure=summary["closed_mouth_ms"],
        warm=summary["ready_ms"],
        unknown=summary["unknown_closures"],
        met=summary["timing_target_met"],
        fps=summary.get("mean_fps"),
    )


def build(args):
    groups = [
        curve(
            args.driver,
            "设备与实渲",
            "Windows WASAPI 实际输出等长的全零音频。嘴形取自大肥鱼真实渲染后的参数，播放器按原合成音量驱动。未测量房间声学延迟。",
        ),
        curve(
            args.stall,
            "延迟复现",
            "每次故意等待 275 毫秒才递交口型。渲染器跳到当时的播放位置，开头错过的帧无法补回。曲线保留了最初等待的样本。",
        ),
        curve(
            args.before,
            "修复前",
            "旧版在收到同步请求后才开始计算口型时间。第 119 轮记录到约 275 毫秒的播放采样间隔，拖慢了后面的整句话。此处保留该轮异常。",
        ),
    ]
    if args.release:
        groups.insert(
            0,
            curve(
                args.release,
                "交付版长测",
                "已批准缓存与静音播放时钟驱动真实 Cubism 渲染。轮流验证播完和中途打断，间隔约 20 秒。此页可以逐轮核对完整播放的原始曲线。",
            ),
        )
        assert groups[0]["duration"] >= 3600
    value = json.dumps(groups, allow_nan=False, ensure_ascii=False, separators=(",", ":"))
    template = Path(__file__).with_name("timing_review.html").read_text(encoding="utf8")
    assert template.count("{{DATA}}") == 1
    result = template.replace("{{DATA}}", value.replace("<", "\\u003c"))
    path = BASE / "同步复验.html"
    path.write_text(result, encoding="utf8")
    print(path, [(g["run"], len(g["plots"])) for g in groups])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--driver", default="av-i2l72_o4")
    parser.add_argument("--stall", default="av-24lmzbpn")
    parser.add_argument("--before", default="av-8j13v8qx")
    parser.add_argument("--release", help="Include the completed post-fix long run")
    build(parser.parse_args())
