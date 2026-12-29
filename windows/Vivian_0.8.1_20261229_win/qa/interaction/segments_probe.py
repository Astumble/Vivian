"""Build a fresh library from two deliberate lab approvals, exercise the v1 dispatcher."""

import json, sys, time, shutil, os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / p) for p in (".", "app", "app/src", "harness/python/sdk/src")]
from qa.gsv_training.fixtures import load_clips
from native_app.clients import install
from native_app.commercial import _desktop_handler
from native_app.interaction.audio import Silent
from native_app.interaction.library import scope
from native_app.live2d.profile import save
from vivian_agent.bootstrap.workspace import close_workbench
from vivian_agent.service import LocalService

out = ROOT / "reports/interaction" / time.strftime("segments-%Y%m%d-%H%M%S")
inbox = out / "workspace/VoiceInbox"
inbox.mkdir(parents=True)
print(out, flush=True)
os.environ.update(
    VIVIAN_HOME=str(out / "data"), VIVIAN_API_KEY="", VIVIAN_LEARN="0", VIVIAN_BASE_URL="http://127.0.0.1:1"
)
service = LocalService(inbox.parent, host_url="http://127.0.0.1:1")
service.dispatcher = None
install(service.workbench)
host = _desktop_handler(service, "segments")
history = []


def request(op, **args):
    result = host.interaction.request(dict(version=1, op=op, args=args))
    assert result["ok"], result
    return result


def run():
    request("runtime.start")
    host.companion.call("runtime.start")
    session = host.interaction.live
    speech = session.speech
    assert speech.player.sink is Silent and not session.listener.open
    fixtures = ROOT / "reports/interaction/fixtures"
    manifest = json.loads((fixtures / "phrases.json").read_text(encoding="utf8"))
    sample = load_clips()[0]
    shutil.copyfile(ROOT / "reports/gsv_training/samples/fixture-01.wav", inbox / "reference.wav")
    (clip,) = request("voice.import", filename="reference.wav", rights=True)["clips"]
    request("voice.label", clip=clip["id"], text=sample["text"], lang="zh", emotion="自然", approved=True)
    request("voice.reference", clip=clip["id"])
    settings = session.studio.snapshot()
    key = scope(settings, "自然")
    head = "你好，今天我们一起检查声音。"
    second = manifest[0]["text"]
    for i, (line, path, asr) in enumerate(
        [
            (
                head,
                ROOT / "reports/interaction/speech-20261229-011528/test.wav",
                "你好,今天我们一起检查声音。",
            ),
            (second, fixtures / manifest[0]["file"], manifest[0]["transcript"]),
        ]
    ):
        dest = session.root / f"verified-{i}.wav"
        shutil.copyfile(path, dest)
        item = speech.library.screen(key, line, "自然", dest, asr, settings["ref"]["path"])
        request("library.approve", item=item["id"], confirm=True)
    if second != "好的，我先检查一下。":
        raise AssertionError(second)
    spoken = []
    attempts = []

    def observe(text):
        session.spoken(text)
        spoken.append(text)

    def unexpected(text, *args, **kw):
        attempts.append(text)
        raise RuntimeError("本次验证拒绝实时生成")

    speech.on_spoken = observe
    speech.models.synthesize = unexpected
    for text in (head + "\n" + second, "不" + second, "只有3次，" + second, head + second):
        spoken.clear()
        attempts.clear()
        baseline = host.companion.call("state.get")["seq"]
        start = time.monotonic()
        request("speech.say", text=text)
        speech.job.result(20)
        end = host.companion.call("state.get")["seq"]
        history.append(
            dict(
                input=text,
                played=list(spoken),
                synthesis_requested=list(attempts),
                route=speech.route,
                elapsed=round(time.monotonic() - start, 3),
                stage_events=end - baseline,
                silent=True,
            )
        )
        save(out / "report.json", history)
        if text.startswith(head):
            assert spoken == [head, second] and not attempts and speech.route == "library" and end > baseline
        else:
            assert not spoken and attempts == [text] and speech.route == "text"
    # Verify timing on a blank stage and when the utterance joins an earlier motion.
    clocks = []
    for i in range(24):
        ticket = session.new()
        if i % 2:
            session.stage("motion.perform", scene="work", turn=ticket.turn)
            time.sleep(0.18)
        base = host.companion.call("state.get")["seq"]
        start = time.perf_counter()
        speech.say(ticket, head)
        player = speech.player
        while not player.active and time.perf_counter() - start < 0.2:
            time.sleep(0.001)
        assert player.active is ticket and speech.route == "library"
        first = time.perf_counter()
        ready = bool(host.companion.call("state.get")["active"])
        while time.perf_counter() - first < 0.1:
            packet = host.companion.stage.packet
            if (player.sync and player.sync["ok"] and player.sync["seq"] == packet["seq"] > base
                    and packet.get("envelope") and host.companion.call("state.get")["active"]):
                break
            time.sleep(0.001)
        else:
            raise AssertionError(("missing sync", base, player.sync))
        when = time.perf_counter()
        origin = packet["started"] + packet.get("voiceStart", 0)
        offset = abs(time.time() - origin - player.position) * 1000
        assert offset <= 100 and when - start <= 0.2
        request("speech.stop")
        speech.job.result(1)
        assert not player.active and not host.companion.call("state.get")["active"]
        clocks.append(dict(stage_seq=packet["seq"], ready_at_assignment=ready,
                           wait_ms=round((when-first)*1000,3), start_ms=round((when-start)*1000,3),
                           clock_offset_ms=round(offset,3), voice_start=packet.get("voiceStart",0)))
        save(out / "clocks.json", clocks)
    request("all.stop")
    assert not speech.player.active and len(speech.library.rows) == 2
    print("PASS", flush=True)


try:
    run()
finally:
    host.interaction.close()
    host.companion.close()
    close_workbench(service.workbench)
