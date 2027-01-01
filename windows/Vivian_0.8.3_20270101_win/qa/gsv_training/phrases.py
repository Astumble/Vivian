"""Measure the actual hit rate on a small, fixed set of locally predicted lines."""

import hashlib
import json
from pathlib import Path
import sys
import tempfile
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
from verify import AREA, fixtures
from native_app.interaction.models import LocalModels
from native_app.interaction.quality import inspect_voice
from native_app.interaction.predict import EXAMPLES, Predictor
from native_app.interaction.audio import read_wav


def run():
    out = Path(tempfile.mkdtemp(dir=AREA, prefix="phrases-"))
    prediction = Predictor(out / "prediction")
    mark = time.monotonic()
    report = prediction.fit()
    predictor = Predictor(out / "prediction")
    assert prediction.report == predictor.report
    print(out.name, report, flush=True)
    cases = []
    for expected, _, held_out in EXAMPLES:
        query = held_out.split("|")[0]
        top = predictor.rank(query, 1)[0]
        assert prediction.rank(query, 1) == [top]
        cases.append(dict(query=query, line=expected, top=top))
    cases.append(dict(query=None, line="请稍等一下。", top=None))
    (out / "network-test.json").write_text(
        json.dumps(dict(report=report, cases=cases), ensure_ascii=False, indent=2), encoding="utf8"
    )
    ref = fixtures()[0]
    client = LocalModels(out)
    passed = 0
    try:
        for i, case in enumerate(cases, 1):
            text = case["line"]
            for attempt in range(2):
                audio = out / f"line-{i:02d}-{attempt + 1}.wav"
                start = time.monotonic()
                client.synthesize(text, ref, audio, seed=31 + attempt)
                synth = time.monotonic()
                result = client.transcribe(audio)
                transcribed = time.monotonic()
                qa = inspect_voice(audio, text, result, ref["path"])
                done = time.monotonic()
                rate, x = read_wav(audio)
                row = dict(
                    line=text,
                    attempt=attempt + 1,
                    output=audio.name,
                    sha256=hashlib.sha256(audio.read_bytes()).hexdigest(),
                    seconds=round(len(x) / rate, 3),
                    synthesis=round(synth - start, 3),
                    asr=round(transcribed - synth, 3),
                    check=round(done - transcribed, 3),
                    quality=qa,
                )
                with (out / "results.jsonl").open("a", encoding="utf8") as f:
                    f.write(json.dumps(row, ensure_ascii=False) + "\n")
                print(
                    text,
                    attempt + 1,
                    result,
                    qa["status"],
                    qa["issues"],
                    qa.get("speaker", {}).get("score"),
                    row["synthesis"],
                    flush=True,
                )
                if qa["status"] == "pass":
                    passed += 1
                    break
    finally:
        client.close()
    score = dict(passed=passed, lines=len(cases), seconds=round(time.monotonic() - mark, 1))
    print(score)
    (out / "summary.json").write_text(json.dumps(score, indent=2), encoding="utf8")


if __name__ == "__main__":
    run()
