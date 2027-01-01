"""Replay an isolated synthesis batch and challenge the production audio library."""

import argparse
from collections import defaultdict
from hashlib import sha256
import json
from pathlib import Path
import re
import sys
import tempfile

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from verify import AREA, fixtures
from native_app.interaction.audio import read_wav, write_wav
from native_app.interaction.library import Library, scope
from native_app.interaction.quality import inspect_voice


def check(batch):
    out = Path(tempfile.mkdtemp(prefix="quality-", dir=AREA))
    lib = Library(out)
    reference = Path(fixtures()[0]["path"])
    rows = defaultdict(list)
    for line in (batch / "results.jsonl").read_text(encoding="utf8").splitlines():
        item = json.loads(line)
        path = batch / item["output"]
        if path.parent != batch or path.resolve() != path or not path.is_file():
            raise ValueError("测试文件路径无效")
        data = path.read_bytes()
        assert sha256(data).hexdigest() == item["sha256"]
        (out / path.name).write_bytes(data)
        rows[item["line"]].append(item)
    key = scope(dict(profile="qa", binding="fish", version="base", key="test"), "自然")
    report = dict(
        source=batch.name, cases=[], faults={}, used_secondary=0, accepted=0, total=len(rows)
    )
    # Simulate review of the two full length, directly matching phrases first.
    for text, trials in sorted(rows.items(), key=lambda entry: -entry[1][0]["seconds"]):
        case = dict(text=text, passed=False, tests=[])
        for trial in trials:
            t = trial["quality"]["transcript"]
            path = out / trial["output"]
            row = lib.screen(key, text, "自然", path, t, reference)
            q = row["quality"]
            case["tests"].append(
                dict(file=trial["output"], before=trial["quality"]["status"], after=q)
            )
            if q["status"] != "pass":
                try:
                    lib.approve(row["id"], True)
                except ValueError:
                    continue
                raise AssertionError("异常条目可以进入正式库")
            if q["speaker"].get("anchors"):
                report["used_secondary"] += 1
                assert len(q["speaker"]["anchors"]) == 2
            assert not lib.match(key, text, "自然")
            lib.approve(row["id"], True)
            assert lib.match(key, text, "自然") == path
            assert not lib.match(key, "不" + text, "自然")
            assert not lib.match(key, text + "1", "自然")
            assert not lib.match("different", text, "自然")
            assert not lib.match(key, text, "激动")
            case["passed"] = True
            report["accepted"] += 1
            break
        report["cases"].append(case)
        print(text, case["passed"], case["tests"][-1]["after"]["issues"], flush=True)
    rate, x = read_wav(reference)
    rng = np.random.default_rng(4)
    t = np.arange(len(x)) / rate
    noise = rng.normal(0, 0.05, len(x))
    line = fixtures()[0]["text"]
    faults = {
        "short_burst": x + noise * 5 * ((t > 1) & (t < 1.1)),
        "broadband": x + noise,
        "intermittent": x + noise * (np.arange(len(x)) % 2500 < 900),
        "hiss": x + noise * ((t > 1) & (t < 3)),
        "hum": x + 0.03 * np.sin(2 * np.pi * 50 * t) * ((t > 2) & (t < 4)),
        "tonal": x + 0.06 * np.sin(2 * np.pi * 1000 * t) * ((t > 2) & (t < 3)),
        "clipped": x * 9.0,
        "silence": x * 0.0,
        "pause": np.concatenate((x[: rate * 3], np.zeros(rate * 2), x[rate * 3 :])),
    }
    with tempfile.TemporaryDirectory(dir=out) as tmp:
        path = Path(tmp) / "altered.wav"

        def record(name, voice, rate, readback=line):
            write_wav(path, rate, voice)
            result = inspect_voice(path, line, readback, reference)
            report["faults"][name] = result
            assert result["status"] != "pass", (name, result)

        for name, signal in faults.items():
            record(name, signal, rate)
        for factor in (0.58, 0.72, 0.84, 1.21, 1.4, 1.65, 1.83):
            record("shift_" + str(factor), x, round(rate * factor))
        for name, transcript in (
            ("negation", "不" + line),
            ("changed_number", "1" + line),
            ("missing_asr", ""),
        ):
            record(name, x, rate, transcript)
    report["faults_blocked"] = len(report["faults"])
    (out / "report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf8"
    )
    print(out.name, {k: v for k, v in report.items() if k not in ("cases", "faults")})


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--batch", required=True)
    name = parser.parse_args().batch
    if not re.fullmatch(r"phrases-[a-z0-9_]+", name):
        parser.error("只接受固定短句测试编号")
    folder = (AREA / name).resolve(strict=True)
    if folder.parent != AREA.resolve():
        raise ValueError("不能使用外部路径")
    check(folder)
