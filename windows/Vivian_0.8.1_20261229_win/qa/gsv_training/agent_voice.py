"""A real Harness asks for interaction.speech.predict, then confirms, changes or cancels.

Only a local provider returns fixed synthetic tool calls. No keys, physical devices
or outside services are used. The speech models and approval bridge are real.
"""
# ruff: noqa: E402 - use the same local environment as the isolated playback probe

from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import sys
import tempfile
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
from conversation import (
    AREA,
    STUDIO,
    CACHED,
    _ModelServer,
    _Completion,
    configure,
    MonkeyPatch,
    seed,
    _desktop_handler,
    LocalService,
    install,
    close_workbench,
    audio,
)
from test_workbench import run_turn

PROMPT = "检查同步演示"
ANSWER = "你好，今天我们一起检查声音。"
GENERAL = "再检查一次"
GENERIC_ANSWER = "好的，我先检查一下。"


def tool(op, **args):
    return _Completion("", tool_call=("interaction", dict(op=op, args=args)))


def wait(check, limit=15):
    until = time.monotonic() + limit
    while time.monotonic() < until:
        if check():
            return
        time.sleep(0.008)
    raise TimeoutError(f"测试第 {check.__code__.co_firstlineno} 行等待超时")


def exercise(host, model, messages, log):
    def call(op, **args):
        result = host.interaction.request(dict(version=1, op=op, args=args))
        assert result["ok"], result
        return result

    host.companion.call("runtime.start")
    call("runtime.start")
    s = host.interaction.live
    engine = s.speech
    player = engine.player
    assert player.sink is audio.Silent and not s.listener.open
    original, _, _ = seed(STUDIO, s.wb.workspace, engine, s.studio)
    assert original == CACHED and len(engine.library.rows) == 1
    call("predict.feedback", query=PROMPT, answer=ANSWER, positive=True, confirm=True)
    call("predict.train")
    wait(lambda: engine.net.report)
    assert call("predict.rank", query=PROMPT)["candidates"][0]["text"] == ANSWER
    assert call("predict.rank", query=GENERAL)["candidates"][0]["text"] == GENERIC_ANSWER
    attempts, played = [], []
    make = s.models.synthesize
    spoken = engine.on_spoken
    screen = engine.library.check
    checks = []

    def inspect(key, text, *args, **kwargs):
        q = screen(key, text, *args, **kwargs)
        checks.append((text, q["status"]))
        log(
            "quality",
            text=text,
            status=q["status"],
            issues=q["issues"],
            transcript=q["transcript"],
            speaker=q.get("speaker", {}).get("score"),
        )
        return q

    def synthesis(text, *args, **kwargs):
        attempts.append(text)
        return make(text, *args, **kwargs)

    def output(text):
        spoken(text)
        played.append((text, engine.route))

    s.models.synthesize = synthesis
    engine.library.check = inspect
    engine.on_spoken = output
    log("ready", training=engine.net.report, model="loopback", speaker=False, mic=False)

    def run(prompt, approval, wanted):
        assert not engine.net.rank(prompt), "测试输入不能触发默认预生成"
        state, events = run_turn(s.wb, prompt, approval)
        results = [r["data"]["ok"] for r in events if r["type"] == "ToolResult"]
        assert state["status"] == "completed", state["status"]
        assert sum(e["type"] == "ApprovalRequested" for e in events) == len(wanted)
        assert results == wanted, results
        return state

    for enabled, choice, name in [(True, "deny", "denied"), (False, "allow", "disabled")]:
        call("settings.set", prediction=enabled, predict=0.25)
        messages.extend([tool("speech.predict", query=PROMPT), _Completion("只保留文字。")])
        run("独立测试" + name, choice, [False])
        assert not engine.speculation and not engine.forecasts and not attempts and not played
        log(name, prediction=enabled, approval=choice, syntheses=0, plays=0)

    call("settings.set", read_aloud=True, prediction=True)
    wait(lambda: not engine.warming.is_alive(), 240)
    assert s.models.recognizer
    log("warm", asr=s.models.recognizer)
    with ThreadPoolExecutor(max_workers=1) as pool:
        for tag, request, predicted, answer, route in [
            ("stock", GENERAL, GENERIC_ANSWER, CACHED, "library"),
            ("match", PROMPT, ANSWER, ANSWER, "forecast"),
            ("different", PROMPT, ANSWER, CACHED, "library"),
        ]:
            blocked = _Completion(answer, blocked=True)
            old = engine.job
            loaded = len(attempts)
            count = len(played)
            messages.extend([tool("speech.predict", query=request), tool("state.get"), blocked])
            turn = pool.submit(run, "隔离语音工具实验" + tag, "allow", [True, True])
            try:
                wait(lambda: blocked.entered.is_set() or turn.done())
                if turn.done():
                    turn.result()
                    raise ValueError("测试回合提前结束")
                assert engine.speculation is not None
                engine.speculation.result(22)
                queue = engine.status()["queue"]
                assert len(checks) == loaded + 1 and checks[-1][0] == predicted, checks
                outcome = "ready" if checks[-1][1] == "pass" else "rejected"
                assert (
                    len(queue) == 1
                    and queue[0]["text"] == predicted
                    and queue[0]["state"] == outcome
                ), queue
                if tag != "stock":
                    assert outcome == "ready", checks
                assert (
                    attempts[loaded:] == [predicted] and len(played) == count and not player.active
                )
                assert len(engine.library.rows) == 1
                payload = json.dumps(model.captured()[-1]["messages"], ensure_ascii=False)
                assert all(
                    k in payload
                    for k in (
                        "interaction_version",
                        "motion_remaining_ms",
                        "mouth_remaining_ms",
                        "expression",
                        "affect",
                    )
                )
                assert all(
                    k not in payload
                    for k in (
                        "X-Fusion-Session",
                        "VIVIAN_STAGE_GRANT",
                        "fixture-01.wav",
                        "candidate.wav",
                    )
                )
                log(
                    "queued",
                    case=tag,
                    approvals=2,
                    candidate=predicted,
                    state=outcome,
                    played=False,
                    entered_library=False,
                    stage_feedback=True,
                )
            finally:
                release = time.monotonic()
                blocked.release.set()
            state = turn.result(45)
            assert state["text"] == answer
            wait(lambda: len(played) > count and player.sync and player.sync.get("ok"))
            wait(lambda: engine.job is not old and engine.job.done())
            assert played[count:] == [(answer, route)] and attempts[loaded:] == [predicted]
            assert not engine.forecasts and len(engine.library.rows) == 1 and not player.active
            assert state["turn_id"] in [
                h["id"] for h in call("memory.query", query=state["text"])["hits"]
            ]
            log(
                "confirmed",
                case=tag,
                route=route,
                spoken=answer,
                syntheses=len(attempts) - loaded,
                plays=len(played) - count,
                elapsed_to_end_s=round(time.monotonic() - release, 3),
            )

    old = engine.job
    count = len(played)
    messages.extend(
        [tool("speech.predict", query=PROMPT), tool("speech.stop"), _Completion(ANSWER)]
    )
    run("隔离语音工具实验取消", "allow", [True, True])
    engine.speculation.result(16)
    time.sleep(0.4)
    assert len(played) == count and not player.active and engine.job is old and not engine.forecasts
    assert len(engine.library.rows) == 1 and not s.timeline.current
    assert not engine.cloud and not s.listener.open and not model.failures
    assert len(model.requests) == len(messages)
    log(
        "cancelled",
        late_playback=False,
        remaining_candidates=0,
        added_to_library=0,
        requests=len(model.requests),
    )


def main():
    out = Path(tempfile.mkdtemp(dir=AREA, prefix="agent-voice-"))
    print(out.name, flush=True)
    start = time.monotonic()

    def log(event, **meta):
        row = dict(event=event, seconds=round(time.monotonic() - start, 3), **meta)
        with (out / "events.jsonl").open("a", encoding="utf8") as f:
            print(json.dumps(row, ensure_ascii=False), file=f)
        print(row, flush=True)

    messages = []
    with _ModelServer(messages) as model, MonkeyPatch.context() as env:
        configure(env, out, model)
        for name in (
            "VIVIAN_TARGET_PROJECT",
            "VIVIAN_VOICE_URL",
            "VIVIAN_VOICE_KEY",
            "VIVIAN_VOICE_ID",
            "DEEPSEEK_API_KEY",
            "M9_JS_AFTER_LOAD",
        ):
            env.delenv(name, raising=False)
        env.setenv("FUSION_WORKSPACE", str(out / "workspace"))
        service = LocalService(out / "workspace", host_url="http://127.0.0.1:1")
        service.dispatcher = None
        install(service.workbench)
        host = _desktop_handler(service, "fixture")
        try:
            exercise(host, model, messages, log)
        finally:
            host.interaction.close()
            host.companion.close()
            close_workbench(service.workbench)
    log("done", external=0, roles="speech.predict, state.get, speech.stop")


if __name__ == "__main__":
    main()
