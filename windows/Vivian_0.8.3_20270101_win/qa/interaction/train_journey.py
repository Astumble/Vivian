"""B06/B07 through the console v1 API using three isolated, synthetic samples."""

import json
import os
from pathlib import Path
import shutil
import sys
import time

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / p) for p in (".", "app", "app/src", "harness/python/sdk/src")]
from qa.gsv_training.fixtures import load_clips
from native_app.clients import install
from native_app.commercial import _desktop_handler
from native_app.interaction.audio import Silent
from native_app.live2d.profile import save
from vivian_agent.bootstrap.workspace import close_workbench
from vivian_agent.service import LocalService

out = ROOT / "reports/interaction" / time.strftime("training-%Y%m%d-%H%M%S")
work = out / "workspace"
inbox = work / "VoiceInbox"
inbox.mkdir(parents=True)
os.environ.update(
    VIVIAN_HOME=str(out / "data"), VIVIAN_API_KEY="", VIVIAN_LEARN="0", VIVIAN_BASE_URL="http://127.0.0.1:1"
)
service = LocalService(work, host_url="http://127.0.0.1:1")
service.dispatcher = None
install(service.workbench)
host = _desktop_handler(service, "training-qa")
evidence = []
print(out, flush=True)


def record(**kwargs):
    row = dict(at=time.strftime("%Y-%m-%dT%H:%M:%S%z"), **kwargs)
    evidence.append(row)
    save(out / "report.json", evidence)
    print(row, flush=True)


def call(op, **args):
    result = host.interaction.request(dict(version=1, op=op, args=args))
    assert result["ok"], result
    return result


def state():
    return call("state.get")["studio"]


def run():
    call("runtime.start")
    s = host.interaction.live
    assert s.speech.player.sink is Silent and not s.listener.open
    call("voice.select", name="demo", binding="fish")
    fixtures = load_clips()
    for index, sample in enumerate(fixtures[:3]):
        path = ROOT / f"reports/gsv_training/samples/fixture-0{index + 1}.wav"
        shutil.copyfile(path, inbox / path.name)
        (clip,) = call("voice.import", filename=path.name, rights=True)["clips"]
        call("voice.label", clip=clip["id"], text=sample["text"], lang="zh", emotion="自然", approved=True)
        if not index:
            call("voice.reference", clip=clip["id"])
    original = call("train.start", gpt_epochs=1, sovits_epochs=1, batch_size=1)["task"]
    call("train.control", task=original, action="cancel")
    s.studio.thread.join(120)
    assert state()["tasks"][-1]["status"] == "cancelled" and len(state()["versions"]) == 1
    record(cancelled=original, no_candidate=True)
    key = call("train.control", task=original, action="resume")["task"]
    assert original != key
    call("train.control", task=key, action="pause")
    time.sleep(1.0)
    assert state()["tasks"][-1]["status"] == "paused"
    record(restarted=key, paused=True)
    call("train.control", task=key, action="resume")
    deadline = time.monotonic() + 1500
    previous = None
    while time.monotonic() < deadline:
        status = call("state.get")
        task = status["studio"]["tasks"][-1]
        if previous != (task["status"], task["progress"]):
            previous = (task["status"], task["progress"])
            record(
                status=task["status"],
                progress=task["progress"],
                stage=task["stage"],
                changes=task["changes"],
                loss=task["losses"][-1:],
                available_gb=status["resources"]["available"],
            )
        if task["status"] in ("done", "cancelled", "failed"):
            break
        time.sleep(0.5)
    assert task["status"] == "done" and all(task["changes"][model] > 0 for model in ("gpt", "sovits")), task
    assert not host.interaction.request(dict(version=1, op="train.activate", args=dict(version=key)))["ok"]
    digests = []
    for version in ("base", key):
        call("speech.say", version=version, text="你好，今天我们一起检查声音。")
        s.speech.job.result(480)
        recent = call("state.get")["library"]
        candidates = [r for r in recent if json.loads(r["scope"])[2] == version]
        assert candidates
        chosen = next((row for row in candidates if row["quality"]["status"] == "pass"), candidates[0])
        sha = s.speech.library.rows[chosen["id"]]["digest"]
        record(
            version=version,
            sha256=sha,
            tts_pid=s.models.tts.proc.pid,
            weights=s.studio.current["versions"][version].get("digest",{}),
            quality=chosen["quality"],
            route=s.speech.route,
            tries=len(candidates),
        )
        assert not chosen["approved"] and (s.speech.route == "local") == (
            chosen["quality"]["status"] == "pass"
        )
        digests.append(sha)
    assert digests[0] != digests[1] and not call("state.get")["output"]["speaker"]
    call("train.activate", version=key, confirm=True)
    assert state()["active"] == key
    previous = s.models.tts.proc.pid
    call("runtime.stop")
    call("runtime.start")
    assert state()["active"] == key
    restored = host.interaction.live
    settings = restored.studio.snapshot()
    assert set(settings["weights"])=={"gpt","sovits"}
    assert restored.models.prepare_tts(settings["weights"], ref=settings["ref"]) == "ready"
    pid = restored.models.tts.proc.pid
    assert previous != pid
    record(restored=key, reloaded_pid=pid, previous_pid=previous)
    call("train.activate")
    assert state()["active"] == "base"
    record(ok=True, unreviewed_denied=True, changed_audio=True, switched=key, rollback=state()["active"])


try:
    run()
finally:
    host.interaction.close()
    host.companion.close()
    close_workbench(service.workbench)
