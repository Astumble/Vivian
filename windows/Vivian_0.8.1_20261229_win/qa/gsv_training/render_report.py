"""Independently summarize stored rendered frames and timing records, including outliers."""

import argparse
from hashlib import sha256
import json
import math
from pathlib import Path
import re
import statistics
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from av_check import AREA, ROOT, correlate


def samples(values, limit):
    ordered = sorted(values)
    if not ordered:
        return None
    if not all(math.isfinite(v) and v >= 0 for v in ordered):
        raise ValueError("出现负值或无效的时间")
    return dict(
        count=len(ordered),
        min=ordered[0],
        median=round(statistics.median(ordered), 3),
        p95=ordered[math.ceil(0.95 * len(ordered)) - 1],
        max=ordered[-1],
        limit=limit,
        over=sum(v > limit for v in ordered),
    )


def summarize(source, partial=False):
    entries = [
        json.loads(s) for s in (source / "events.jsonl").read_text(encoding="utf8").splitlines()
    ]
    info = entries[0]
    ready = next(e for e in entries if e["event"] == "ready")
    assert info["event"] == "start" and info["folder"] == source.name
    assert ready["source"] == "core" and ready["model"] == "fish"
    duration = info.get("seconds", 0)
    output = info["output"]
    driver = output == "driver-zero"
    done = entries[-1]["event"] == "done"
    cycles = [row for row in entries if row["event"] == "cycle"]
    assert cycles
    if not partial:
        assert done and len(cycles) == entries[-1]["cycles"]
        if duration:
            assert entries[-1]["elapsed"] >= duration
        assert len(cycles) >= 2
    stopped = []
    lags = []
    sync = []
    closures = []
    weak = []
    dispatch = []
    radius = info.get("correlation_window_ms", 250)
    assert radius in (250, 500)
    trace = sha256()
    for i, row in enumerate(cycles):
        assert row["index"] == i
        assert row["backend"] in (("wasapi", "waveOut") if driver else ("silent",))
        raw = (source / f"frames-{i:02}.json").read_bytes()
        trace.update(raw)
        record = json.loads(raw)
        assert record["driver"] == driver and record["index"] == i
        assert record["first"] <= record["closed"] and record["frames"]
        assert abs(row["first_position_ms"] - (record["first"] - record["started"]) * 1000) < 0.011
        if "sync" in record:
            packet = record["sync"]
            latency = round((packet["returned"] - packet["received"]) * 1000, 2)
            assert latency == row["dispatch_ms"]
            assert abs(packet["played_at_ms"] - packet["origin"] * 1000) < 1.1
            dispatch.append(latency)
        if not record["cancel"]:
            if partial:
                lags.append(abs(row["lag_ms"]))
                sync.append(row["correlation"])
                continue
            replay = correlate(
                record["clocks"], record["frames"], record["source"], record["duration"], radius
            )
            for field in ("lag_ms", "correlation", "frames", "mouth_range"):
                assert replay[field] == row[field], (i, field)
            lags.append(abs(replay["lag_ms"]))
            sync.append(replay["correlation"])
            if replay["correlation"] < 0.65:
                extra = correlate(
                    record["clocks"], record["frames"], record["source"], record["duration"], 800
                )
                gaps = [
                    round(1000 * (b[0] - a[0]), 2)
                    for a, b in zip(record["clocks"], record["clocks"][1:])
                ]
                weak.append(
                    dict(
                        index=i,
                        recorded_lag_ms=replay["lag_ms"],
                        peak_correlation=replay["correlation"],
                        extended_lag_ms=extra["lag_ms"],
                        extended_correlation=extra["correlation"],
                        max_sampling_gap_ms=max(gaps),
                    )
                )
        else:
            stop = record["cancel"]
            assert abs((record["closed"] - stop) * 1000 - row["stop_ms"]) < 0.011
            stopped.append(row["stop_ms"])
            if "closed_mouth_ms" in row:
                tail = [(t, v) for t, v in record["frames"] if t >= stop]
                index = max((k for k, (_, v) in enumerate(tail) if v > 0.03), default=-1)
                if len(tail) > index + 2:
                    first = round((tail[index + 1][0] - stop) * 1000, 2)
                    assert first == row["closed_mouth_ms"]
                    closures.append(first)
    changed = []
    version = source / "versions.json"
    if version.exists():
        for name, expected in json.loads(version.read_text(encoding="utf8")).items():
            path = (ROOT / name).resolve()
            if (
                not path.is_relative_to(ROOT)
                or not path.is_file()
                or sha256(path.read_bytes()).hexdigest() != expected
            ):
                changed.append(name)
    report = dict(
        run=source.name,
        profile=ready["model"],
        renderer=ready["source"],
        output=output,
        device=cycles[0]["backend"],
        finished=done,
        cycles=len(cycles),
        duration=entries[-1].get("elapsed"),
        requested_seconds=duration,
        stimulus_delay_ms=info.get("delay_ms", 0),
        analysis_radius_ms=radius,
        weak_alignment=weak,
        dispatch_ms_range=[min(dispatch), max(dispatch)] if dispatch else None,
        frames_sha256=trace.hexdigest(),
        ready_ms=next(
            (row.get("device_startup_ms") for row in entries if row["event"] == "enable"), None
        ),
        code_hashes_recorded=version.exists(),
        changed_sources=changed,
        first_ms=samples([row["first_position_ms"] for row in cycles], 200),
        stop_ms=samples(stopped, 300),
        absolute_lag_ms=samples(lags, 100),
        lowest_correlation=min(sync) if sync else None,
        closed_mouth_ms=samples(closures, 300),
        unknown_closures=len(stopped) - len(closures),
    )
    if duration:
        frames = [c["rendered"] for c in cycles]
        assert all(b > a for a, b in zip(frames, frames[1:]))
        measure = cycles[-1]["elapsed"] - cycles[0]["elapsed"]
        report["rendered_frames"] = frames[-1]
        report["mean_fps"] = round((frames[-1] - frames[0]) / measure, 2) if measure else None
        for key in ("handles", "working_mb", "private_mb"):
            values = [c[key] for c in cycles]
            report[key] = dict(first=values[0], min=min(values), peak=max(values), last=values[-1])
    limit_fields = ("first_ms", "stop_ms", "absolute_lag_ms")
    report["timing_target_met"] = (
        done and not weak and all(report[k] and not report[k]["over"] for k in limit_fields)
    )
    return report


def markdown(r):
    name = r["run"]
    title = "静音时钟与大肥鱼渲染" if r["output"] == "silent-clock" else "全零设备输出与大肥鱼渲染"
    intro = f"共 {r['cycles']} 轮。"
    if r.get("duration"):
        intro += f"实测 {r['duration']:.1f} 秒。"
    if r.get("rendered_frames"):
        intro += (
            f"最后一次心跳累计 {r['rendered_frames']:,} 帧，采样首尾平均每秒 {r['mean_fps']} 帧。"
        )
    if r.get("ready_ms"):
        intro += f"另计设备启用和预热 {r['ready_ms']} 毫秒。"
    if r.get("stimulus_delay_ms"):
        intro += f"每轮在收到播放时钟后人为延迟 {r['stimulus_delay_ms']} 毫秒再交付口型消息。"
    lines = [
        f"# {title}",
        "",
        intro,
        "",
        "| 计时项 | 次数 | 中位数 | P95 | 最大 | 目标上限 | 超限数 |",
        "|---|---:|---:|---:|---:|---:|---:|",
    ]
    for field, label in (
        ("first_ms", "命中到时钟首次前进"),
        ("stop_ms", "发出打断到关闭输出"),
        ("absolute_lag_ms", "完整播放时的口型偏差绝对值"),
        ("closed_mouth_ms", "打断到持续合嘴"),
    ):
        value = r[field]
        if value:
            lines.append(
                f"| {label} | {value['count']} | {value['median']} | {value['p95']} | {value['max']} | {value['limit']} | {value['over']} |"
            )
    lines += [
        "",
        "所有时间均以毫秒计。前两项统计开始与打断事件，完整播放才会参与同步分析。"
        f"原始帧重新计算得到的最低相关系数为 {r['lowest_correlation']}。"
        "延迟来自播放位置与渲染后镜像口型曲线的对齐。没有测量空气传播或真实扬声器声音。",
    ]
    if r["dispatch_ms_range"]:
        low, high = r["dispatch_ms_range"]
        lines.append(f"同步请求用时 {low}–{high} 毫秒。已逐轮检查播放起点和舞台时钟。")
    if r["stimulus_delay_ms"]:
        lines.append(
            "故障注入期间不会补画错过的帧。偏差衡量恢复后的对齐，也计入开始时仍未送达的样本。"
        )
    for finding in r["weak_alignment"]:
        lines += [
            "",
            f"**第 {finding['index'] + 1} 轮对齐不足**　原始 ±{r['analysis_radius_ms']} 毫秒范围内，"
            f"最佳偏差 {finding['recorded_lag_ms']} 毫秒，相关系数仅 {finding['peak_correlation']}。"
            f"以 ±800 毫秒复查估计偏差 {finding['extended_lag_ms']} 毫秒，相关系数 "
            f"{finding['extended_correlation']}。最大播放时钟采样间隔 {finding['max_sampling_gap_ms']} 毫秒。"
            "表格保留原始结果，该轮计入失败。",
        ]
    if r["unknown_closures"]:
        lines.append(f"本轮有 {r['unknown_closures']} 次中断未记录足够的持续合嘴证据。")
    else:
        lines.append(
            "持续合嘴按最后一次嘴形值大于 0.03 之后连续至少两帧回落来计算，使用第一帧时间。"
        )
    if r.get("private_mb"):
        m = r["private_mb"]
        h = r["handles"]
        lines += [
            "",
            f"宿主进程首轮私有内存 {m['first']} MiB，末轮 {m['last']} MiB，峰值 {m['peak']} MiB。"
            f"句柄数从 {h['first']} 到 {h['last']}。统计不含浏览器子进程。",
        ]
    if r["code_hashes_recorded"]:
        status = "与当前文件一致" if not r["changed_sources"] else "以下文件与本轮启动时不同"
        lines += ["", f"[启动时文件摘要](versions.json) {status}。"]
        for file in r["changed_sources"]:
            lines.append(f"- {file}")
    else:
        lines += ["", "此轮未记录代码版本。"]
    lines += ["", f"[逐轮日志](events.jsonl) · [统计数据](metrics.json) · 复验编号 {name}", ""]
    return "\n".join(lines)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("folder")
    p.add_argument("--partial", action="store_true")
    p.add_argument("--write", action="store_true")
    options = p.parse_args()
    if not re.fullmatch("av-[a-z0-9_]+", options.folder) or options.partial and options.write:
        p.error("必须提供本机渲染编号。中途检查不可写入验收结果。")
    source = (AREA / options.folder).resolve(strict=True)
    if source.parent != AREA.resolve():
        p.error("仅允许本机验证目录")
    data = summarize(source, options.partial)
    body = json.dumps(data, ensure_ascii=False, indent=2)
    if options.write:
        (source / "metrics.json").write_text(body + "\n", encoding="utf8")
        (source / "SUMMARY.md").write_text(markdown(data), encoding="utf8")
    print(body)


if __name__ == "__main__":
    main()
