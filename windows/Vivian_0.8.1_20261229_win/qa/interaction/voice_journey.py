"""Synthetic only. Actual CPU models, private stage, Harness test provider and host services."""

import json
import shutil
import sys
import time
from pathlib import Path
import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [
    str(ROOT / p)
    for p in (".", "app", "app/src", "tests", "harness/python/sdk/src", "harness/python/sdk/tests")
]
# ruff: noqa: E402 -- load the local fixtures and app only after installing project paths.
from qa.gsv_training.fixtures import load_clips
from test_commands_runtime import _ModelServer, _Completion
from test_workbench import configure, run_turn
from gsv_training.test_relevance import OFF_TOPIC
from pytest import MonkeyPatch
from native_app.commercial import _desktop_handler
from native_app.clients import install
from native_app.interaction.audio import read_wav, write_wav, resample, Silent
from native_app.interaction.listening import Gate, Utterance
from vivian_agent.service import LocalService
from vivian_agent.bootstrap.workspace import close_workbench

out = ROOT / "reports/interaction" / time.strftime("journey-%Y%m%d-%H%M%S")
work = out / "workspace"
inbox = work / "VoiceInbox"
inbox.mkdir(parents=True)
print(out, flush=True)


def record(**r):
    with (out / "observations.jsonl").open("a", encoding="utf8") as stream:
        print(json.dumps(dict(r, at=time.strftime("%Y-%m-%dT%H:%M:%S%z")), ensure_ascii=False), file=stream)
    print(r, flush=True)


def wait_for(test, timeout=30):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        result = test()
        if result:
            return result
        time.sleep(0.02)
    raise TimeoutError(str(test))


def call(op, **args):
    r = host.interaction.request(dict(version=1, op=op, args=args))
    assert r.get("ok"), r
    return r


def exercise():
    sample = load_clips()[0]
    source = ROOT / "reports/gsv_training/samples/fixture-01.wav"
    shutil.copyfile(source, inbox / "source.wav")
    host.companion.call("runtime.start")
    call("runtime.start")
    session = host.interaction.live
    assert session.speech.player.sink is Silent and not session.listener.open
    (clip,) = call("voice.import", filename="source.wav", rights=True)["clips"]
    call("voice.transcribe", clip=clip["id"])
    text = wait_for(lambda: call("state.get")["studio"]["clips"][0]["text"], 180)
    record(transcript=text, model=session.models.recognizer)
    call("voice.label", clip=clip["id"], text=sample["text"], lang="zh", emotion="自然", approved=True)
    call("voice.reference", clip=clip["id"])
    rate, x = read_wav(source)
    y = np.pad(resample(x, rate, 16000), (3200, 16000))
    vad = Utterance.for_input(540)
    assert vad.detector is not None, "Silero detector missing"
    utterances = [z for i in range(0, len(y) - 320, 320) if (z := vad.feed(y[i : i + 320])) is not None]
    assert utterances
    path = out / "vad.wav"
    write_wav(path, 16000, np.concatenate(utterances))
    before = time.perf_counter()
    transcript = session.models.transcribe(path)
    assert transcript
    record(
        endpoint=len(utterances),
        detector="Silero",
        asr_ms=(time.perf_counter() - before) * 1000,
        text=transcript,
    )
    for mode in ("ptt", "wake", "duplex"):
        gate = Gate(mode, "你好")
        if mode == "wake":
            assert gate.accept("背景声") is None
            phrase = gate.accept("你好，" + transcript)
        else:
            phrase = gate.accept(transcript)
        assert phrase
        session.hear(phrase, mode)
        assert session.draft == phrase and not session.listener.open
        record(mode=mode, decision=session.last_decision["action"], draft=True, hardware=False)
    assert not call("memory.query", query="离线测试")["hits"]
    call("predict.feedback", query=query, answer=answer, positive=True, confirm=True)
    call("predict.train")
    net = wait_for(lambda: call("state.get")["output"]["network"])
    ranking = call("predict.rank", query=query)["candidates"]
    record(network=net, ranking=ranking)
    assert ranking[0]["text"] == answer
    call("settings.set", prediction=True, predict=0.25)
    for negative in OFF_TOPIC:
        assert call("predict.rank", query=negative)["candidates"] == []
        call("predict.prepare", query=negative)
        assert not call("state.get")["output"]["queue"] and session.speech.speculation is None
    record(no_candidate=len(OFF_TOPIC), queued=0, speaking=bool(session.speech.player.active))
    call("predict.prepare", query=query)
    session.speech.speculation.result(300)
    future = call("state.get")["output"]["queue"]
    record(
        predicted=future, active=host.companion.call("state.get")["active"], recording=session.listener.open
    )
    assert not session.speech.player.active and not session.speech.library.rows
    if future and future[0]["state"] == "ready":
        t = session.timeline.current
        call("speech.say", text=answer)
        assert session.timeline.current is t
        wait_for(lambda: session.speech.player.active)
        assert session.speech.route == "forecast"
        record(confirmed=session.speech.route)
        call("speech.stop")
    call("settings.set", prediction=False)
    call("speech.say", text=answer)
    wait_for(lambda: not call("state.get")["output"]["busy"], 300)
    results = call("state.get")["library"]
    record(generated=[r["quality"] for r in results], route=session.speech.route)
    good = next(r for r in results if r["quality"]["status"] == "pass")
    call("library.approve", item=good["id"], confirm=True)
    call("settings.set", read_aloud=True)
    base = host.companion.stage.packet["seq"]
    completed, events = run_turn(service.workbench, "请用演示句检查同步")
    assert completed["status"] == "completed"
    player = session.speech.player
    wait_for(lambda: player.active, 2)
    assert player.active.turn == completed["turn_id"] and session.speech.route == "library"
    # Player.active is assigned before the sink begins. Require the actual, fresh
    # speech.sync acknowledgment and its envelope, with the same 100 ms bound.
    before_sync = time.perf_counter()
    while time.perf_counter() - before_sync < 0.1:
        packet = host.companion.stage.packet
        sync = player.sync or {}
        if (sync.get("ok") and sync["seq"] == packet["seq"] > base and packet.get("envelope")
                and host.companion.call("state.get")["active"]):
            break
        time.sleep(0.001)
    else:
        raise AssertionError(("missing stage sync", base, player.sync, packet.get("seq")))
    origin = packet["started"] + packet.get("voiceStart", 0)
    offset = abs(time.time() - origin - player.position) * 1000
    record(
        stage_seq=packet["seq"],
        sync_wait_ms=(time.perf_counter() - before_sync) * 1000,
        voice_start=packet.get("voiceStart", 0),
        clock_offset_ms=offset,
    )
    assert offset <= 100
    call("task.pause")
    time.sleep(0.12)
    one = player.position
    time.sleep(0.12)
    assert one == player.position and not host.companion.call("state.get")["active"]
    call("task.resume")
    wait_for(lambda: player.position > one + 0.05, 1)
    assert player.sync["ok"] and player.sync["seq"] > packet["seq"]
    assert host.companion.call("state.get")["active"]
    stamp = time.perf_counter()
    call("speech.stop")
    wait_for(lambda: not player.active, 1)
    ms = (time.perf_counter() - stamp) * 1000
    record(
        turn=completed["turn_id"],
        cached=True,
        paused=True,
        resumed=True,
        stop_ms=ms,
        active=host.companion.call("state.get")["active"],
        memory=completed["memory"]["status"],
    )
    assert ms <= 300 and not host.companion.call("state.get")["active"]
    assert completed["turn_id"] in [h["id"] for h in call("memory.query", query="演示句检查同步")["hits"]]
    # Explicitly approve one more generated long example before testing short lines.
    call("batch.start", texts=["好的，我先检查一下。"])
    session.speech.batch.future.result(300)
    first = call("state.get")
    record(preparation=first["output"]["batch"])
    for row in first["library"]:
        if row["text"] == "好的，我先检查一下。" and row["quality"]["status"] == "pass":
            assert not row["approved"]
            call("library.approve", item=row["id"], confirm=True)
            break
    call("settings.set", read_aloud=False, busy=True, cooldown=0)
    call("batch.start")
    batch_task = session.speech.batch
    token = batch_task.status()["id"]
    call("batch.pause", task=token)
    call("batch.next", task=token, text="再见。")
    wait_for(lambda: batch_task.status()["status"] == "paused", 300)
    paused = batch_task.status()
    assert not paused["current"] and paused["pending"][0] == "再见。"
    record(paused_batch=paused)
    call("batch.resume", task=token)
    session.speech.batch.future.result(900)
    report = call("state.get")
    batch = report["output"]["batch"]
    assert batch["rows"][len(paused["rows"])]["text"] == "再见。"
    results = report["library"]
    record(
        batch=batch,
        library=len(results),
        speaker=report["output"]["speaker"],
        playing=report["output"]["playing"],
    )
    assert batch["status"] == "done" and len(batch["rows"]) == 9 and not session.speech.player.active
    assert not report["output"]["speaker"] and not report["input"]["open"]
    assert all(
        not row["approved"] for row in results if row["text"] not in (answer, "好的，我先检查一下。")
    )

    def batch_decision(action):
        current = call("state.get")["decision"]
        return current.get("source") == "batch" and current.get("action") == action

    wait_for(lambda: batch_decision("delay"), 3)
    call("settings.set", busy=False)
    wait_for(lambda: batch_decision("proactive"), 3)
    notice = call("state.get")
    assert notice["caption"] == "常用语预制完成，请查看质检候选。"
    assert not notice["output"]["playing"] and not notice["output"]["speaker"]
    record(batch_notice=notice["caption"], busy_deferred=True, speaker=False, playing=False)
    call("batch.start", texts=["请稍等一下。", "再见。"])
    time.sleep(0.25)
    call("batch.stop")
    session.speech.batch.future.result(10)
    assert call("state.get")["output"]["batch"]["status"] == "stopped"
    record(batch_cancelled=True)
    call("speech.say", text="这句话会在完成前被取消。")
    time.sleep(0.25)
    call("speech.stop")
    session.speech.job.result(8)
    assert not player.active and len(call("state.get")["library"]) == len(results)
    record(cancelled_without_entry=True)
    library = session.speech.library
    old = library.rows[good["id"]].copy()
    original_path = library.resolve(old["id"])
    call("library.regenerate", item=old["id"])
    session.speech.batch.future.result(300)
    matching = call("library.page", query=answer, status="pending")
    fresh = matching["rows"][0]
    assert fresh["id"] != old["id"] and fresh["scope"] == old["scope"] and fresh["style"] == old["style"]
    assert fresh["source"] == "local" and not fresh["approved"]
    assert library.resolve(fresh["id"]) != original_path
    assert old == library.rows[old["id"]] and old["approved"]
    assert library.match(old["scope"], answer, old["style"]) == original_path
    assert not session.speech.player.active and not session.batch_notice
    record(
        regenerated=fresh["id"],
        quality=fresh["quality"],
        original=old["id"],
        original_preserved=True,
        auto_approved=False,
        playing=False,
        ok=True,
    )


query = "检查同步演示"
answer = "你好，今天我们一起检查声音。"
with _ModelServer([_Completion(answer)]) as model, MonkeyPatch.context() as env:
    configure(env, out, model)
    service = LocalService(work, host_url="http://127.0.0.1:1")
    service.dispatcher = None
    install(service.workbench)
    host = _desktop_handler(service, "local")
    try:
        exercise()
    finally:
        if host.interaction.live:
            record(logs=list(host.interaction.logs)[:6])
        host.interaction.close()
        host.companion.close()
        close_workbench(service.workbench)
