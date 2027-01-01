"""Build an offline, script-free listening report from explicit local QA runs."""

import argparse
import html
import json
from pathlib import Path
import re
import sys
from urllib.parse import quote

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from verify import AREA
from native_app.interaction.audio import read_wav


def esc(s):
    return html.escape(str(s), quote=True)


def folder(prefix, key):
    if not re.fullmatch(prefix + "-[a-z0-9_]+", key):
        raise ValueError("需要指定测试编号")
    path = (AREA / key).resolve(strict=True)
    if path.parent != AREA.resolve():
        raise ValueError("只读取测试报告")
    return path


def link(path):
    path = path.resolve(strict=True)
    return quote(path.relative_to(AREA.resolve()).as_posix(), safe="/._-")


def read(path):
    return json.loads(path.read_text(encoding="utf8"))


def lines(path):
    return [json.loads(line) for line in path.read_text(encoding="utf8").splitlines() if line]


def listen(audio, label):
    return (
        f'<audio controls preload="none" aria-label="{esc(label)}" src="{link(audio)}">'
        f'<a href="{link(audio)}">打开音频</a></audio>'
    )


def waveform(path):
    rate, x = read_wav(path)
    peaks = np.array([float(abs(w).max()) for w in np.array_split(x, 120)])
    y = np.minimum(1.0, peaks / max(float(np.quantile(peaks, 0.96)), 0.01))
    bars = []
    for i, value in enumerate(y):
        h = 2 + round(62 * value)
        bars.append(f'<rect x="{i * 4}" y="{(68 - h) / 2}" width="2.7" height="{h}" rx="1.3"/>')
    wave = (
        '<svg class="wave" viewBox="0 0 480 68" aria-hidden="true" preserveAspectRatio="none">'
        + "".join(bars)
        + "</svg>"
    )
    return wave, round(len(x) / rate, 2)


def compare(run):
    entries = lines(run / "events.jsonl")
    assert entries[-1]["event"] == "done" and entries[-1]["rollback"]
    previews = {item["version"]: item for item in entries if item["event"] == "preview"}
    assert previews["base"]["expected"] == previews["trained"]["expected"]
    cards = []
    for key, prefix, title in (("base", "A", "训练前"), ("trained", "B", "训练后")):
        media = run / "player" / (key + ".wav")
        wave, length = waveform(media)
        voice = previews[key]["result"]
        cards.append(f"""<article class="sample {key}"><div class="row"><h3><b>{prefix}</b>{title}</h3>
          <span>{length:.2f} 秒</span></div>{wave}{listen(media, title)}
          <div class="row small"><span>参考音色相似度</span><strong>{voice["speaker"]["score"]:.3f}</strong></div>
          <div class="row small"><span>本地回读</span><span>{esc(voice["transcript"])}</span></div></article>""")
    intro = (
        f'<p class="line">“{esc(previews["base"]["expected"])}”</p>'
        "<p>两段使用相同参考音、台词和随机种子。先听字音和停顿，再听两段音色是否一致。</p>"
    )
    reference = next((run / "workspace/VoiceInbox").glob("fixture-01.wav"))
    out = intro + '<div class="pair">' + "".join(cards) + "</div>"
    out += (
        "<details><summary>对照用的系统合成参考音</summary>"
        + listen(reference, "参考音")
        + "</details>"
    )
    return out


def phrases(run):
    data = read(run / "report.json")
    rows = []
    for c in data["cases"]:
        correct = next((test for test in c["tests"] if test["after"]["status"] == "pass"), None)
        if not correct:
            continue
        result = correct["after"]
        extra = result["speaker"].get("anchors")
        qualification = "双样本复核" if extra else "直接通过"
        rows.append(f"""<li><div><strong>{esc(c["text"])}</strong>
          <small>{qualification} · {result["duration"]:.2f} 秒</small></div>
          {listen(run / correct["file"], c["text"])}</li>""")
    assert len(rows) == data["accepted"]
    failures = data["faults"]
    table = []
    labels = {
        "short_burst": "短促爆音",
        "broadband": "全段杂音",
        "intermittent": "间歇噪声",
        "hiss": "局部底噪",
        "hum": "持续低频嗡声",
        "tonal": "固定音调",
        "silence": "空白录音",
        "pause": "过长停顿",
        "clipped": "削波",
        "negation": "否定词改变",
        "changed_number": "数字改变",
        "missing_asr": "缺少转录",
    }
    for key, item in failures.items():
        assert item["status"] != "pass"
        name = labels.get(key, "音高与语速变化 × " + key.removeprefix("shift_"))
        status = "拦截" if item["status"] == "reject" else "待复核"
        table.append(
            f"<tr><td>{esc(name)}</td><td>{status}</td><td>{esc('、'.join(item['issues']))}</td></tr>"
        )
    text = (
        f"<p>基础模型生成了 {len(data['cases'])} 句常用语。每句最多试两次，"
        f"共 {len(rows)} 句至少有一个版本通过。先在实验档案确认两条长句，"
        f"再用它们复核其中 {data['used_secondary']} 条短句的音色。</p>"
    )
    text += '<ul class="phrases">' + "".join(rows) + "</ul>"
    text += (
        "<details><summary>" + str(len(table)) + " 个故障样本均未进入可播放库</summary>"
        "<p>对于明显异常的声音直接拒绝，证据不足的保留待复核。这两种状态都不能进入正式语音库。</p>"
        "<table><thead><tr><th>测试输入</th><th>处置</th><th>发现的问题</th></tr></thead><tbody>"
        + "".join(table)
        + "</tbody></table></details>"
    )
    return text


def bounds(rows, field):
    values = [abs(row[field]) for row in rows if row.get(field) is not None]
    return f"{min(values):.0f}–{max(values):.0f}"


def timing(run, asr, forecast):
    items = lines(run / "events.jsonl")
    assert items[0]["output"] == "driver-zero" and items[-1]["event"] == "done"
    enable = next(x["device_startup_ms"] for x in items if x["event"] == "enable")
    rows = [r for r in items if r["event"] == "cycle"]
    assert all(r["backend"] == "wasapi" for r in rows)
    cards = []
    for label, field, target in (
        ("命中缓存到驱动进度", "first_position_ms", 200),
        ("打断到关闭输出", "stop_ms", 300),
        ("渲染口型偏差", "lag_ms", 100),
    ):
        cards.append(
            f"<div><small>{label}</small><b>{bounds(rows, field)} <em>毫秒</em></b>"
            f"<small>目标 ≤ {target} 毫秒</small></div>"
        )
    report = read(asr / "report.json")
    prediction = lines(forecast / "evidence.jsonl")
    batch = {x["event"]: x for x in prediction}
    assert batch["done"]["stale_ignored"] and batch["done"]["unconfirmed_silent"]
    ready = next(item for item in prediction if item.get("when") == "ready")
    early = next(item for item in prediction if item.get("when") == "running")
    closure = ""
    if any(row.get("closed_mouth_ms") is not None for row in rows):
        closure = f"<p>打断到画面持续合嘴用了 {bounds(rows, 'closed_mouth_ms')} 毫秒。音频输出的关闭时间另计。</p>"
    return (
        f'<div class="timing">{"".join(cards)}</div>'
        f"<p>启用设备先用全零数据预热，耗时 {enable:.0f} 毫秒。"
        f"随后 {len(rows)} 轮测试使用 Windows 共享音频输出和大肥鱼实际渲染。"
        "偏差来自镜像口型与驱动进度的对齐，未测扬声器到人耳的声音延迟。</p>"
        f"{closure}"
        f"<p>预测语音已经就绪时，确认回复后 {ready['after_confirm_ms']:.1f} 毫秒启动静音播放。"
        f"如果在生成中途确认，这次仍需 {early['after_confirm_ms'] / 1000:.1f} 秒。"
        "两种情况均只生成一次。没有确认的预测不会播放。</p>"
        f"<p>中文识别首次加载用了 {report['cold']:.1f} 秒。"
        f"{len(report['clips'])} 条离线测试中有 {report['correct']} 条回读一致，"
        f"短句热识别中位数为 {report['median_short']:.2f} 秒。实际环境请另测麦克风、回声和背景噪声。</p>"
    )


def build(opts):
    studio = folder("studio", opts.studio)
    quality = folder("quality", opts.quality)
    driver = folder("av", opts.driver)
    asr = folder("recognition", opts.asr)
    forecast = folder("prediction", opts.forecast)
    template = Path(__file__).with_name("review.html").read_text(encoding="utf8")
    docs = [
        ("训练记录", studio / "events.jsonl"),
        ("质检明细", quality / "report.json"),
        ("播放记录", driver / "events.jsonl"),
        ("识别明细", asr / "report.json"),
        ("预测记录", forecast / "evidence.jsonl"),
    ]
    evidence = "".join(f'<a href="{link(file)}">{esc(name)}</a>' for name, file in docs)
    report = (
        template.replace("{{COMPARE}}", compare(studio))
        .replace("{{PHRASES}}", phrases(quality))
        .replace("{{TIMING}}", timing(driver, asr, forecast))
        .replace("{{EVIDENCE}}", evidence)
    )
    assert "{{" not in report and "autoplay" not in report and report.count("<audio") == 12
    path = AREA / "验收试听.html"
    path.write_text(report, encoding="utf8")
    print(path)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    for key in ("studio", "quality", "driver", "asr", "forecast"):
        parser.add_argument("--" + key, required=True)
    build(parser.parse_args())
