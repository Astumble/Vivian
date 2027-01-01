"""B06 end-to-end, isolated synthetic voice only. No sound device."""

from pathlib import Path
import sys, time, shutil

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / p) for p in (".", "app", "app/src", "harness/python/sdk/src")]
from qa.gsv_training.fixtures import load_clips
from native_app.interaction.studio import Studio, fingerprint
from native_app.interaction.models import LocalModels
from native_app.interaction.quality import inspect_voice
from native_app.live2d.profile import save

fixtures = load_clips()
out = ROOT / "reports/interaction" / time.strftime("fit-%Y%m%d-%H%M%S")
inbox = out / "workspace/VoiceInbox"
inbox.mkdir(parents=True)
studio = Studio(inbox.parent, out / "vault")
backend = LocalModels(out / "vault")
log = []


def record(**row):
    log.append(dict(row, at=time.strftime("%Y-%m-%dT%H:%M:%S%z")))
    save(out / "results.json", log)
    print(row, flush=True)


try:
    studio.select("demo", "fish")
    for i, s in enumerate(fixtures[:3]):
        source = Path(s["path"])
        assert source.resolve().parent == ROOT / "reports/gsv_training/samples"
        shutil.copyfile(source, inbox / source.name)
        (clip,) = studio.ingest(source.name, rights=True)
        studio.label(clip["id"], s["text"], s["lang"], "自然", True)
        if i == 0:
            studio.reference(clip["id"])
    key = studio.submit(1, 1, 1)
    studio.control(key, "pause")
    assert studio.state()["tasks"][-1]["status"] == "paused"
    time.sleep(1)
    studio.control(key, "resume")
    deadline = time.monotonic() + 1200
    seen = ""
    while time.monotonic() < deadline:
        job = studio.state()["tasks"][-1]
        if (job["status"], job["progress"]) != seen:
            seen = job["status"], job["progress"]
            record(**{k: v for k, v in job.items() if k not in ("input", "losses")})
        if job["status"] in ("failed", "done", "cancelled"):
            break
        time.sleep(0.5)
    assert job["status"] == "done" and all(job["changes"][s] > 0 for s in ("gpt", "sovits"))
    try:
        studio.activate(key)
        raise AssertionError("unapproved activation")
    except PermissionError:
        record(denied_before_review=True)
    text = "你好，今天我们一起检查声音。"
    hashes = []
    for version in ["base", key]:
        settings = studio.snapshot(version, preview=True)
        dest = out / "vault" / (version + ".wav")
        backend.synthesize(text, settings["ref"], dest, settings["weights"])
        recognized = backend.transcribe(dest)
        result = inspect_voice(dest, text, recognized, settings["ref"]["path"])
        hashes.append(fingerprint(dest))
        record(version=version, sha256=hashes[-1], quality=result)
    assert hashes[0] != hashes[1]
    studio.activate(key, confirm=True)
    assert studio.snapshot()["version"] == key
    studio.activate()
    assert studio.snapshot()["version"] == "base"
    record(activated=key, rollback="base", different_waveforms=True)
finally:
    studio.close()
    backend.close()
