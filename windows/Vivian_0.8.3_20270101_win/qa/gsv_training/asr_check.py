"""Compare real local short utterance ASR to fixed prompts, with all devices closed."""

import argparse
import json
import re
import statistics
import sys
from pathlib import Path
import tempfile
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
from verify import AREA, fixtures
from native_app.interaction.models import LocalModels
from native_app.interaction.quality import canonical


def run(batch, fallback):
    dest = Path(tempfile.mkdtemp(prefix="recognition-", dir=AREA))
    client = LocalModels(dest)
    start = time.monotonic()
    report = dict(clips=[], private_test=True)
    try:
        recognized = client.prepare_asr()
        report.update(recognizer=recognized, cold=round(time.monotonic() - start, 3))
        print(dest.name, recognized, report["cold"], flush=True)
        assert recognized == "paraformer"
        examples = [
            (batch / item["output"], item["line"])
            for item in map(
                json.loads, (batch / "results.jsonl").read_text(encoding="utf8").splitlines()
            )
        ]
        fast = []
        for path, line in examples + [(Path(x["path"]), x["text"]) for x in fixtures()]:
            if path.resolve().parent not in (batch, (AREA / "samples").resolve()):
                raise ValueError("只允许本轮的合成样本")
            begin = time.monotonic()
            transcript = client.transcribe(path)
            seconds = round(time.monotonic() - begin, 4)
            if path.parent == batch:
                fast.append(seconds)
            item = dict(
                file=path.name,
                expected=line,
                recognized=transcript,
                ok=canonical(line) == canonical(transcript),
                duration=seconds,
            )
            report["clips"].append(item)
            if not item["ok"]:
                print(item, flush=True)
        if fallback:
            report["secondary"] = client.prepare_asr("en")
            assert report["secondary"] == "whisper"
            assert client.prepare_asr() == "paraformer"
        report["correct"] = sum(i["ok"] for i in report["clips"])
        report["median_short"] = statistics.median(fast)
        report["max_short"] = max(fast)
        print(
            report["correct"],
            len(report["clips"]),
            report["median_short"],
            report["max_short"],
            flush=True,
        )
    finally:
        client.close()
        (dest / "report.json").write_text(
            json.dumps(report, ensure_ascii=False, indent=2), encoding="utf8"
        )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--batch", required=True)
    parser.add_argument("--fallback", action="store_true")
    opts = parser.parse_args()
    if not re.fullmatch(r"phrases-[a-z0-9_]+", opts.batch):
        parser.error("请指定短句测试编号")
    source = (AREA / opts.batch).resolve(strict=True)
    if source.parent != AREA.resolve():
        parser.error("只可使用本机合成样本")
    run(source, opts.fallback)
