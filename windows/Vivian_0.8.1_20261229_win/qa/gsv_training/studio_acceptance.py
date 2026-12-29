"""Drive the real local Studio and its model clients in a disposable test profile only."""

import argparse
import json
from pathlib import Path
import shutil
import sys
import tempfile
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
from verify import AREA, fixtures, summary
from native_app.interaction.studio import Studio
from native_app.interaction.models import LocalModels
from native_app.interaction.quality import inspect_voice


def deny(function, exception=PermissionError):
    try:
        function()
    except exception:
        return True
    raise AssertionError("未拦截未经确认的操作")


def wait_for(fn, limit=15):
    end = time.monotonic() + limit
    while time.monotonic() < end:
        if result := fn():
            return result
        time.sleep(0.12)
    raise TimeoutError("等待本地训练状态超时")


def test(run, preview):
    start = time.monotonic()

    def event(name, **extra):
        report = dict(event=name, elapsed=round(time.monotonic() - start, 3), **extra)
        with (run / "events.jsonl").open("a", encoding="utf8") as file:
            file.write(json.dumps(report, ensure_ascii=False) + "\n")
        print(json.dumps(report, ensure_ascii=False), flush=True)

    event("start", directory=run.name, private_test=True)
    home = run / "workspace"
    inbox = home / "VoiceInbox"
    inbox.mkdir(parents=True)
    studio = Studio(home, home / "studio")
    client = LocalModels(run / "player")
    sources = fixtures()[:4]
    try:
        studio.select("testvoice", "fish")
        first = None
        for i, source in enumerate(sources):
            file = Path(source["path"])
            shutil.copyfile(file, inbox / file.name)
            assert deny(lambda: studio.ingest(file.name))
            items = studio.ingest(file.name, rights=True, denoise=True, normalize=True)
            assert len(items) == 1 and items[0]["approved"] is False
            clip = items[0]["id"]
            assert deny(lambda: studio.reference(clip), ValueError)
            studio.label(clip, source["text"], "zh", "自然", True)
            if i == 0:
                first = clip
                studio.reference(first)
        state = studio.state()
        assert state["active"] == "base" and state["reference"] == first
        event(
            "ingest",
            approved=len(state["clips"]),
            binding=state["binding"],
            rejected_no_rights=True,
            rejected_unreviewed_reference=True,
        )

        def status(key):
            return next(row for row in studio.state()["tasks"] if row["id"] == key)

        task = studio.submit(gpt_epochs=2, sovits_epochs=2, batch_size=2)
        wait_for(lambda: status(task)["progress"] >= 0.025, 45)
        studio.control(task, "pause")
        wait_for(lambda: list((home / "studio/training" / task).glob("fit-*/pause")))
        assert status(task)["status"] == "paused"
        studio.control(task, "resume")
        wait_for(lambda: not list((home / "studio/training" / task).glob("fit-*/pause")))
        assert status(task)["status"] == "running"
        stop_time = time.monotonic()
        studio.control(task, "cancel")
        wait_for(lambda: status(task)["status"] == "cancelled")
        studio.thread.join(10)
        assert not studio.thread.is_alive() and len(studio.state()["versions"]) == 1
        event(
            "paused_resumed_cancelled",
            cancel_ms=round(1000 * (time.monotonic() - stop_time), 1),
            no_publication=True,
        )
        resumed = studio.control(task, "resume")
        assert resumed != task
        event("restart", params=status(resumed)["params"])
        last = None

        def complete():
            nonlocal last
            snap = status(resumed)
            if last != snap["progress"]:
                last = snap["progress"]
                event("progress", stage=snap["stage"], progress=last, loss=snap.get("loss"))
            if snap["status"] in ("failed", "cancelled", "interrupted"):
                raise RuntimeError(snap["message"])
            return snap if snap["status"] == "done" else None

        finished = wait_for(complete, 1800)
        studio.thread.join(10)
        assert not studio.thread.is_alive()
        assert set(finished["changes"]) == {"sovits", "gpt"}
        assert deny(lambda: studio.activate(resumed))
        assert studio.state()["active"] == "base"
        version = studio.snapshot(resumed, preview=True)
        meta = summary(Path(version["weights"]["gpt"]).parent)
        assert all(m["clips"] == 4 and len(m["losses"]) == 4 for m in meta.values())
        event("pending", weights=meta, rejected_early_activation=True)
        if preview:
            line = "现在可以继续刚才的测试了。"
            for name, voce in (("base", studio.snapshot()), ("trained", version)):
                begin = time.monotonic()
                target = run / "player" / (name + ".wav")
                client.synthesize(line, voce["ref"], target, voce["weights"])
                synth = time.monotonic() - begin
                readback = client.transcribe(target)
                qc = inspect_voice(target, line, readback, voce["ref"]["path"])
                event(
                    "preview",
                    version=name,
                    expected=line,
                    result=qc,
                    synthesis_seconds=round(synth, 3),
                )
                assert readback and qc["content"] == 1 and qc["status"] == "pass", qc
            client.close()
        # This confirmation is isolated in a new QA profile and can never activate a user's role.
        studio.activate(resumed, confirm=True)
        assert studio.snapshot()["version"] == resumed
        studio.close()
        studio = Studio(home, home / "studio")
        assert studio.snapshot()["version"] == resumed
        studio.activate()
        assert studio.snapshot()["version"] == "base"
        studio.select("fish")
        assert not studio.state()["clips"] and len(studio.state()["versions"]) == 1
        event("done", activation_persisted=True, rollback=True, profiles_isolated=True)
    finally:
        studio.close()
        client.close()


if __name__ == "__main__":
    args = argparse.ArgumentParser()
    args.add_argument(
        "--preview", action="store_true", help="Generate and transcribe A/B samples silently"
    )
    opts = args.parse_args()
    test(Path(tempfile.mkdtemp(prefix="studio-", dir=AREA)), opts.preview)
