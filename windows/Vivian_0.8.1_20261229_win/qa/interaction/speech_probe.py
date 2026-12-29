"""Exercise local offline TTS + ASR with a synthetic, rights-cleared fixture."""

import sys, json, time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / p) for p in (".", "app", "app/src", "harness/python/sdk/src")]
from qa.gsv_training.fixtures import load_clips
from native_app.interaction.models import LocalModels
from native_app.interaction.audio import read_wav

out = ROOT / "reports/interaction" / time.strftime("speech-%Y%m%d-%H%M%S")
out.mkdir(parents=True)
sample = load_clips()[0]
start = time.monotonic()
backend = LocalModels(out)
try:
    voice = out / "test.wav"
    prompt = "你好，今天我们一起检查声音。"
    backend.synthesize(prompt, sample, voice)
    rate, samples = read_wav(voice)
    assert len(samples) > rate * 0.4 and abs(samples).max() > 0.02
    timing = time.monotonic() - start
    text = backend.transcribe(voice)
    original = backend.transcribe(Path(sample["path"]))
    assert original and text
    result = dict(
        expected=prompt,
        transcript=text,
        reference_text=original,
        seconds=len(samples) / rate,
        rate=rate,
        synthesis_seconds=timing,
        elapsed=time.monotonic() - start,
    )
    (out / "result.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf8")
    print(result)
finally:
    backend.close()
