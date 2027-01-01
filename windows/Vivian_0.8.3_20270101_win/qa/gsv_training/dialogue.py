"""Spoken Mandarin fixtures -> PCM segmentation -> local ASR -> decision. No devices or actions."""

import argparse
import json
from pathlib import Path
import re
import sys
import tempfile
import time

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from verify import AREA
from native_app.interaction.audio import read_wav, resample, write_wav
from native_app.interaction.flow import decide
from native_app.interaction.listening import Gate, Utterance
from native_app.interaction.models import LocalModels

PROMPTS = [
    ("wake", "薇薇安，请暂停一下。", "pause"),
    ("wake", "薇薇安，紧急停止。", "cancel"),
    ("wake", "薇薇安，请继续。", "resume"),
    ("wake", "薇薇安，先不要出声。", "silent"),
    ("wake", "请你先等一下。", "ignore"),
    ("ptt", "麻烦帮我暂停一下。", "pause"),
    ("ptt", "不用暂停。", "brief"),
    ("ptt", "我还没说完。", "listen"),
    ("ptt", "我正在开会，请保持安静。", "silent"),
    ("ptt", "我先去睡觉了，等我明天再看结果。", "silent"),
    ("ptt", "请简单说一下。", "brief"),
    ("ptt", "可以详细解释一下吗？", "deep"),
    ("duplex", "紧急停止。", "cancel"),
    ("duplex", "暂停一下。", "pause"),
    ("duplex", "我刚才说的是暂停这个词。", "brief"),
    ("duplex", "暂时不要打扰我。", "silent"),
    ("duplex", "先让我说完。", "listen"),
    ("duplex", "我明白了。", "gesture"),
    ("duplex", "不用解释，简单说一句。", "brief"),
]


def create_waves(root):
    from win32com.client import dynamic

    voice = dynamic.Dispatch("SAPI.SpVoice")
    voices = voice.GetVoices()
    chinese = next(
        (
            token
            for token in (voices.Item(i) for i in range(voices.Count))
            if "804" in token.GetAttribute("Language").split(";")
        ),
        None,
    )
    if not chinese:
        raise RuntimeError("请检查本机中文合成语音")
    voice.Voice = chinese
    for i, (_, text, _) in enumerate(PROMPTS):
        target = root / f"input-{i:02d}.wav"
        stream = dynamic.Dispatch("SAPI.SpFileStream")
        stream.Format.Type = 22
        stream.Open(str(target), 3, False)
        try:
            voice.AudioOutputStream = stream
            assert voice.AudioOutputStream is not None
            voice.Speak(text, 16)
        finally:
            stream.Close()
        assert target.is_file() and target.stat().st_size > 1024


def record(root):
    create_waves(root)
    client = LocalModels(root / "offline")
    result = []
    try:
        print(root.name, client.prepare_asr(), flush=True)
        for i, (mode, line, expected) in enumerate(PROMPTS):
            speed = time.perf_counter()
            rate, x = read_wav(root / f"input-{i:02d}.wav")
            x = resample(x, rate, 16000)
            chunks = np.pad(x, (0, 16000 + (-len(x)) % 320)).reshape(-1, 320)
            vad = Utterance.for_input(540)
            speech = [seg for chunk in chunks if (seg := vad.feed(chunk)) is not None]
            if not speech:
                raise AssertionError(line)
            segmented = root / f"vad-{i:02d}.wav"
            write_wav(segmented, 16000, np.concatenate(speech))
            recognized = client.transcribe(segmented)
            item = dict(
                index=i,
                mode=mode,
                prompt=line,
                recognized=recognized,
                expected=expected,
                pieces=len(speech),
                detector="silero" if vad.detector else "level",
                seconds=round(time.perf_counter() - speed, 4),
            )
            result.append(item)
            with (root / "asr.jsonl").open("a", encoding="utf8") as stream:
                stream.write(json.dumps(item, ensure_ascii=False) + "\n")
        return result
    finally:
        client.close()


def evaluate(source, rows):
    passed = 0
    for row in rows:
        text = Gate(row["mode"]).accept(row["recognized"])
        state = "paused" if row["expected"] == "resume" else "idle"
        action = decide(text, task=state)["action"] if text else "ignore"
        row.update(accepted=text, action=action)
        if action == row["expected"]:
            passed += 1
        else:
            print(row["prompt"], row["recognized"], action, "=>", row["expected"])
    output = dict(source=source.name, total=len(rows), passed=passed, details=rows)
    with tempfile.NamedTemporaryFile(
        mode="w", dir=source, prefix="verdict-", suffix=".json", encoding="utf8", delete=False
    ) as f:
        json.dump(output, f, ensure_ascii=False, indent=2)
    print(Path(f.name).name, passed, len(rows))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--replay")
    opt = parser.parse_args()
    if opt.replay:
        if not re.fullmatch(r"dialogue-[a-z0-9_]+", opt.replay):
            parser.error("请使用对话复验编号")
        source = (AREA / opt.replay).resolve(strict=True)
        if source.parent != AREA.resolve():
            parser.error("仅允许合成验证素材")
        rows = [
            json.loads(line)
            for line in (source / "asr.jsonl").read_text(encoding="utf8").splitlines()
        ]
    else:
        source = Path(tempfile.mkdtemp(prefix="dialogue-", dir=AREA))
        rows = record(source)
    evaluate(source, rows)
