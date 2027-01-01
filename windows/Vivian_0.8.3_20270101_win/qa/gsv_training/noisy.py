"""Simulate clean, noisy, and overlapping synthetic speech. No device capture."""

import argparse
import json
from pathlib import Path
import re
import sys
import tempfile
import time
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from verify import AREA, fixtures
from dialogue import PROMPTS, Gate, Utterance, LocalModels, read_wav, resample, write_wav, decide


def segment(front, signal, reference=None):
    parts = []
    first = None
    for i, x in enumerate(signal.reshape(-1, 320)):
        guide = (reference, (i + 1) * 0.020) if reference is not None else None
        chunk = front.feed(x, guide)
        if front.speaking and first is None:
            first = (i + 1) * 20
        if chunk is not None:
            parts.append(chunk)
    if front.speaking:
        remaining = front.flush()
        if remaining is not None:
            parts.append(remaining)
    return first, parts


def run(base):
    out = Path(tempfile.mkdtemp(prefix="acoustics-", dir=AREA))
    print(out.name, flush=True)
    rng = np.random.default_rng(127)
    rate, recording = read_wav(fixtures()[0]["path"])
    ref = resample(recording, rate, 16000)
    n = 16000 * 9
    source = np.pad(ref, (0, max(0, n - len(ref))))[:n]
    delayed = np.pad(source, (1280, 0))[:n] * 0.38
    ins = dict(
        hiss=rng.normal(0, 0.015, n),
        hum=np.sin(2 * np.pi * 50 * np.arange(n) / 16000) * 0.028,
        tone=np.sin(2 * np.pi * 600 * np.arange(n) / 16000) * 0.045,
        room=rng.normal(0, 0.003, n),
        echo=delayed + rng.normal(0, 0.002, n),
        silence=np.zeros(n),
    )
    report = dict(
        base=base.name,
        reference="fixture-01",
        delay_ms=80,
        echo_gain=0.38,
        negative={},
        conditions={},
    )
    for scenario, value in ins.items():
        candidates = {}
        for name, vad in (("level", Utterance(540)), ("silero", Utterance.for_input(540))):
            if name == "silero":
                assert vad.detector is not None
            barge, chunks = segment(vad, value, source if scenario == "echo" else None)
            candidates[name] = dict(onset_ms=barge, segments=len(chunks))
        report["negative"][scenario] = candidates
    print(report["negative"], flush=True)
    models = LocalModels(out / "offline")
    try:
        report["model"] = models.prepare_asr()
        for scenario in ("clean", "noise", "echo"):
            rows = []
            for i, (mode, prompt, expected) in enumerate(PROMPTS):
                rate, pcm = read_wav(base / f"input-{i:02d}.wav")
                x = resample(pcm, rate, 16000)
                speech = np.pad(x, (6400, 17600 + (-len(x)) % 320))
                noise = rng.normal(0, 0.012 if scenario == "noise" else 0.003, len(speech))
                signal = speech if scenario == "clean" else speech + noise
                if scenario == "echo":
                    signal = signal + delayed[: len(signal)]
                started = time.monotonic()
                detector = Utterance.for_input(540)
                first, pieces = segment(detector, signal, source if scenario == "echo" else None)
                assert detector.detector is not None
                spoken = fixtures()[0]["text"] if scenario == "echo" else ""
                gate = Gate(mode)
                actions = []
                words = []
                for part, chunk in enumerate(pieces):
                    path = out / f"{scenario}-{i:02}-{part}.wav"
                    write_wav(path, 16000, chunk)
                    heard = models.transcribe(path)
                    words.append(heard)
                    phrase = gate.accept(heard, spoken)
                    if phrase:
                        state = "paused" if expected == "resume" else "idle"
                        actions.append(decide(phrase, task=state)["action"])
                actual = actions or ["ignore"]
                voice_start = round(np.argmax(np.abs(speech) > 0.02) / 16)
                record = dict(
                    i=i,
                    mode=mode,
                    prompt=prompt,
                    reference=expected,
                    actual=actual,
                    words=words,
                    parts=len(pieces),
                    onset_ms=first - voice_start if first is not None else None,
                    correct=actual == [expected],
                    processing_ms=round((time.monotonic() - started) * 1000, 1),
                )
                rows.append(record)
                if not record["correct"]:
                    print(scenario, prompt, words, actual, "expected", expected, flush=True)
            good = sum(row["correct"] for row in rows)
            report["conditions"][scenario] = dict(count=len(rows), passed=good, rows=rows)
            print(scenario, good, len(rows), flush=True)
            (out / "results.json").write_text(
                json.dumps(report, ensure_ascii=False, indent=2), encoding="utf8"
            )
    finally:
        models.close()
    assert report["conditions"]["clean"]["passed"] == len(PROMPTS)
    assert not any(r["silero"]["onset_ms"] for r in report["negative"].values())


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--source", required=True)
    name = parser.parse_args().source
    if not re.fullmatch("dialogue-[a-z0-9_]+", name):
        parser.error("请使用本地口令编号")
    folder = (AREA / name).resolve(strict=True)
    if folder.parent != AREA.resolve():
        parser.error("仅支持隔离验证素材")
    run(folder)
