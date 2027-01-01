"""B15. Offline synthesis only. No device, network, approval or library writes."""

from pathlib import Path
import json
import sys
import time

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / p) for p in ("app", "app/src", "harness/python/sdk/src")]
from native_app.interaction.models import LocalModels, GSV
from native_app.interaction.quality import inspect_voice
from native_app.interaction.studio import fingerprint

DEV = [
    "我在听。",
    "现在可以开始了吗？",
    "这是第十二份文件。",
    "你想先看哪一个？",
    "我会把剩下的内容再检查一遍。",
    "请不要关闭窗口。",
]
TEST = [
    "收到。",
    "没问题。",
    "我回来了。",
    "需要帮忙吗？",
    "你准备好了吗？",
    "刚才那句话是什么意思？",
    "今天是星期三。",
    "还剩下三十分钟。",
    "一共是二十六个。",
    "从上午九点到下午两点。",
    "上海今天有雨。",
    "请打开星河项目。",
    "杭州的西湖很美。",
    "小林已经看过这份报告。",
    "如果你想换个方式，我们可以从最简单的地方开始。",
    "等你把这段文字写完，我再接着讲。",
    "这次不用修改文件。",
    "请先别按下一步。",
    "还没有完成的部分我已经标出来了。",
    "我会保留原稿，等你确认后再保存。",
]
FRESH = [
    "好的。",
    "明白了。",
    "我在这里。",
    "请再说一遍。",
    "现在要继续吗？",
    "哪一段还需要解释？",
    "现在是下午三点。",
    "请翻到第二十九页。",
    "还需要五分钟。",
    "下周一有两场会议。",
    "苏州今天很暖和。",
    "明天去南京。",
    "陈晨刚刚完成了检查。",
    "你能看到右边的蓝色按钮吗？",
    "我们可以把问题拆成三个小步骤，先从第一个开始。",
    "等你准备好了，我们再一起核对结果。",
    "不要关闭这个页面。",
    "请先不要发送消息。",
    "这段话的意思还不够清楚。",
    "暂时没有发现错误，我会保留当前记录。",
]
REFS = ["baiteng_ja_short", "baiteng_ja_clean", "baiteng_ja"]


def main() -> None:
    folder = ROOT / ".scratch/interaction" / time.strftime("voice-%Y%m%d-%H%M%S")
    folder.mkdir(parents=True)
    print(folder, flush=True)
    # Optional isolated decoder experiment. The installed interpreter and product files stay untouched.
    if "--candidate" in sys.argv:
        from native_app.interaction import models as module

        worker = Path(module.__file__).with_name("model_worker.py")
        source = worker.read_text(encoding="utf8")
        needle = '        text_split_method="cut0",'
        assert source.count(needle) == 1
        (folder / worker.name).write_text(
            source.replace(needle, "        top_k=3, temperature=0.85,\n" + needle), encoding="utf8"
        )
        module.__file__ = str(folder / "models.py")
    models = LocalModels(folder)
    rows = []
    try:
        refs = []
        for name in REFS:
            path = GSV / "refs" / (name + ".wav")
            text = models.transcribe(path, "ja")
            print(name, text, fingerprint(path), flush=True)
            refs.append(dict(path=str(path), text=text, lang="ja"))
        (folder / "reference.json").write_text(json.dumps(refs, ensure_ascii=False), encoding="utf8")
        models.asr.stop()

        def probe(k, group, lines):
            ref = refs[k]
            for j, line in enumerate(lines):
                dest = folder / f"{group}-{k}-{j:02d}.wav"
                start = time.monotonic()
                row = dict(group=group, k=k, j=j, line=line, pass_qc=False, complete=False)
                try:
                    models.synthesize(line, ref, dest, lang="zh")
                    row.update(tts=round(time.monotonic() - start, 3), pid=models.tts.proc.pid)
                    transcript = models.transcribe(dest, "zh")
                    q = inspect_voice(dest, line, transcript, ref["path"])
                    row.update(
                        q=q,
                        pass_qc=q["status"] == "pass",
                        complete=q["content"] == 1,
                        recognizer=models.recognizer,
                        asr_pid=models.asr.proc.pid,
                    )
                except Exception as exc:
                    row["error"] = str(exc)[:180]
                row["seconds"] = round(time.monotonic() - start, 3)
                rows.append(row)
                with (folder / "rows.jsonl").open("a", encoding="utf8") as f:
                    print(json.dumps(row, ensure_ascii=False), file=f)
                print(
                    dest.name,
                    row.get("error", row["pass_qc"]),
                    row["complete"],
                    row["seconds"],
                    flush=True,
                )

        for k in range(3):
            probe(k, "dev", DEV)

        def score(k):
            return tuple(
                sum(r[field] for r in rows if r["k"] == k) for field in ("pass_qc", "complete")
            )

        chosen = max(range(3), key=score)
        print("scores", list(map(score, range(3))), "chosen", chosen, flush=True)
        if any("q" in r for r in rows):
            probe(chosen, "test", FRESH if "--candidate" in sys.argv else TEST)
    finally:
        models.close()


if __name__ == "__main__":
    main()
