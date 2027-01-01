"""Run the same demo bootstrap as Interaction.vbs with a fresh project and hidden Qt."""
# ruff: noqa: E402 - isolate the application home before importing any UI code

import json
import os
from pathlib import Path
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[2]
SCOPE = "--scope" in sys.argv  # The demo launcher switches argv to --offline-test.
sys.path[:0] = [str(ROOT / p) for p in (".", "app", "app/src", "harness/python/sdk/src")]
out = Path(tempfile.mkdtemp(prefix="demo-", dir=ROOT / "reports/gsv_training"))
os.environ.update(
    VIVIAN_HOME=str(out / "data"),
    FUSION_WORKSPACE=str(out / "workspace"),
    VIVIAN_FLOW_WINDOW="1",
    VIVIAN_LIVE2D_PREVIEW="1",
    VIVIAN_API_KEY="",
    VIVIAN_LEARN="0",
    VIVIAN_BASE_URL="http://127.0.0.1:1",
    QTWEBENGINE_CHROMIUM_FLAGS="--no-proxy-server --disable-backgrounding-occluded-windows "
    "--disable-features=CalculateNativeWinOcclusion "
    "--disable-renderer-backgrounding --disable-background-timer-throttling",
)
for option in (
    "VIVIAN_TARGET_PROJECT",
    "VIVIAN_SHARED_PROJECTS",
    "VIVIAN_LEARNING_PROJECTS",
    "M9_JS_AFTER_LOAD",
    "DEEPSEEK_API_KEY",
    "VIVIAN_VOICE_URL",
    "VIVIAN_VOICE_ID",
    "VIVIAN_VOICE_KEY",
):
    os.environ.pop(option, None)
from scripts import interaction_preview as demo
from vivian_agent import config
from native_app import commercial
from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QApplication

demo.DEMO = out
demo.DATA = out / "data"
demo.WORK = out / "workspace"
now = time.monotonic
started = now()
handler = commercial._desktop_handler
binding = config.bind_service


def record(event, **data):
    row = dict(event=event, t=round(now() - started, 3), **data)
    with (out / "events.jsonl").open("a", encoding="utf8") as f:
        f.write(json.dumps(row, ensure_ascii=False) + "\n")
    print(json.dumps(row, ensure_ascii=False), flush=True)


def observe(*args):
    global host
    real = handler(*args)
    host = real.interaction
    return real


def drive(room):
    from native_app.main import ShellController
    from native_app.pet_window import attach

    QApplication.setAttribute(Qt.ApplicationAttribute.AA_ShareOpenGLContexts)
    app = QApplication([sys.argv[0]])
    app.setQuitOnLastWindowClosed(False)
    attach(app, room)
    shell = ShellController(app)
    window = shell.main
    window.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
    window.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
    window.page.setAudioMuted(True)
    shell.start()
    window.resize(1144, 788)
    page = window.page

    def wait(check, seconds=12):
        limit = now() + seconds
        while now() < limit:
            app.processEvents()
            if check():
                return
            time.sleep(0.007)
        raise TimeoutError("未见条件 " + str(check.__code__.co_firstlineno))

    def js(expr):
        reply = []
        page.runJavaScript(expr, lambda result: reply.append(result))
        wait(lambda: bool(reply), 4)
        return reply[0]

    def delay(seconds):
        until = now() + seconds
        wait(lambda: now() >= until, seconds + 2)

    def shot(label):
        assert window.view.grab().save(str(out / (label + ".png")))

    def click(selector):
        code = "document.querySelector(" + json.dumps(selector) + ")"
        wait(
            lambda: js(
                "(()=>{let b=" + code + ";return !!b&&!b.disabled&&!!b.getClientRects().length})()"
            )
        )
        js(
            "(()=>{let b="
            + code
            + ";b.scrollIntoView({block:'nearest'});b.click();return true;})()"
        )
        record("click", target=selector)

    def running():
        return host.live

    def verify_off():
        assert running() and running().listener.mode == "off" and not running().listener.open
        assert not running().speech.status()["speaker"] and not running().speech.cloud
        assert running().models.tts.proc is None and running().models.asr.proc is None
        assert not running().desk.grants

    def boundaries():
        from native_app.interaction.library import Cloud, scope

        current = running()
        desk = current.desk
        click("#ix-tab-1")
        click("#ix-samples")
        wait(lambda: len(desk.windows) == 2)
        wait(lambda: js("document.querySelector('#ix-selected-window').options.length===2"))
        click("#ix-preview")
        wait(lambda: js("!!document.querySelector('.ix-target img')"))
        # Only approve the two named fixture changes and the exact dummy phrase
        # in this hidden test renderer. Deny any unexpected dialog.
        js("""window.originalQAConfirm=window.confirm;window.confirm=msg=>(
           msg.includes("「独立练习窗口 1」")||msg.endsWith("\\n\\n本机演练。"))""")
        try:
            js("document.querySelector('#ix-block-kind').value='title'")
            js("document.querySelector('#ix-block-value').value='独立练习窗口 1'")
            click("#ix-block-add")
            wait(lambda: bool(desk.exclusions) and not desk.windows)
            wait(lambda: js("!!document.querySelector('#ix-block-remove-0')"))
            assert not js("!!document.querySelector('.ix-target img')")
            shot("blocked")
            click("#ix-samples")
            wait(lambda: any("已加入项目禁止" in r["message"] for r in host.logs))
            wait(lambda: desk.sample_process is None)
            assert not desk.windows
            click("#ix-block-remove-0")
            wait(lambda: not desk.exclusions)
            click("#ix-samples")
            wait(lambda: len(desk.windows) == 2)
            click("#ix-samples-close")
            wait(lambda: not desk.windows and not desk.sample_process)
            record("exclusions", denied=True, preview_cleared=True, reopened=2, grants=0)
            key = scope(current.studio.snapshot(identity_only=True), "自然")
            current.speech.cloud = Cloud("http://127.0.0.1:1", "fixture", key, test=True)
            current.flags["read_aloud"] = True
            click("#ix-tab-2")
            wait(lambda: js("!!document.querySelector('#ix-reserved-lines')"))
            js("document.querySelector('#ix-reserved-lines').closest('details').open=true")
            js("document.querySelector('#ix-reserved-lines').value='本机演练。'")
            click("#ix-reserve")
            wait(lambda: current.speech.status()["reserved"] == ["本机演练。"])
            wait(lambda: js("!document.querySelector('#ix-reserve-clear').hidden"))
            shot("reserve")
            click("#ix-reserve-clear")
            wait(lambda: not current.speech.status()["reserved"])
            record("reservation_ui", granted=1, cleared=True, provider="fixture", playback=False)
        finally:
            js("window.confirm=window.originalQAConfirm")
            current.speech.cloud = None
            current.flags["read_aloud"] = False
            desk.close()
        click("#ix-refresh")
        verify_off()

    def exercise():
        wait(lambda: shell.page_initialized, 50)
        if not js("!!document.querySelector('#view-interaction iframe')"):
            click('[data-view="interaction"]')
        wait(lambda: room.status()["ready"], 80)
        assert room.status()["model"] == "fish"
        record("renderer", view=list(room.status()["clients"]), model="fish")
        click("#open-voice-console")
        click("#ix-start")
        wait(running)
        verify_off()
        if SCOPE:
            boundaries()
        click("#ix-tab-2")
        wait(lambda: js("!!document.querySelector('#ix-tts-text')"))
        assert js("document.querySelector('#ix-tts-text').value") == demo.PHRASE
        if not js("!!document.querySelector('#ix-watch')"):
            raise AssertionError("语音面板会挡住 Live2D，缺少直接预览口型入口")
        click("#ix-watch")
        wait(lambda: bool(running().speech.player.active))
        wait(lambda: not js("document.querySelector('#voice-console').open"))
        wait(lambda: running().speech.player.position > 0.36)
        assert running().speech.route == "library" and running().speech.player.sync["ok"]
        assert room.stage.packet.get("envelope")
        verify_off()
        feedback = running().status()["stage"]
        assert feedback["motion_remaining_ms"] > 0 and feedback["mouth_remaining_ms"] > 0
        record("feedback", **feedback)
        record(
            "playing",
            route=running().speech.route,
            position=running().speech.player.position,
            stage=room.stage.packet["seq"],
            muted=True,
        )
        shot("mouth")
        click("#ix-float-pause")
        wait(lambda: running().timeline.current.paused.is_set())
        wait(lambda: js("document.querySelector('#ix-float-pause').textContent==='继续'"))
        delay(0.28)
        position = running().speech.player.position
        delay(0.32)
        assert abs(running().speech.player.position - position) < 0.05
        shot("paused")
        record("paused", position=position)
        if not js("!!document.querySelector('#ix-float-framing')"):
            raise AssertionError("预览无法切换近景和全身")

        def zoomed():
            return js(
                "document.querySelector('#view-interaction').classList.contains('ix-closeup')"
            )

        assert zoomed()
        click("#ix-float-framing")
        wait(lambda: not zoomed())
        delay(0.32)
        shot("full")
        click("#ix-float-framing")
        wait(zoomed)
        delay(0.26)
        click("#ix-float-pause")
        wait(lambda: running().speech.player.position > position + 0.12)
        assert room.stage.packet.get("envelope")
        click("#ix-float-end")
        wait(lambda: running().speech.player.active is None)
        verify_off()
        assert not room.status()["active"]
        click("#ix-return")
        wait(lambda: js("document.querySelector('#voice-console').open"))
        assert not zoomed()
        wait(lambda: js("!!document.querySelector('#ix-watch')"))
        window.resize(700, 545)
        page.setZoomFactor(1.25)
        delay(0.62)
        click("#ix-watch")
        wait(lambda: running().speech.player.active is not None)
        delay(0.55)
        dim = json.loads(
            js("""JSON.stringify((()=>{
          const el=document.querySelector('.ix-floating'),r=el.getBoundingClientRect();
          return {viewport:[innerWidth,innerHeight],bar:[r.left,r.top,r.right,r.bottom],
            overflow:el.scrollWidth-el.clientWidth,playing:el.innerText}
        })())""")
        )
        record("narrow", **dim)
        assert (
            dim["bar"][0] >= -1 and dim["bar"][2] <= dim["viewport"][0] + 1 and dim["overflow"] <= 1
        )
        assert zoomed()
        shot("narrow")
        wait(lambda: running().speech.player.active is None, 8)
        assert running().speech.last_text == demo.PHRASE
        verify_off()
        click("#ix-return")
        click("#ix-power")
        wait(lambda: not running())
        click("#ix-close")
        assert not zoomed()
        record(
            "done", mic=False, speaker=False, desktop_grants=0, cloud=False, models_started=False
        )

    status = 1
    try:
        exercise()
        status = 0
    except Exception as exc:
        record("failed", error=type(exc).__name__, message=str(exc)[:140])
        shot("failure")
        import traceback

        traceback.print_exc()
    finally:
        window.close()
        QTimer.singleShot(600, app.quit)
        app.exec()
    return status


def bind(port):
    binding(port)
    from native_app import main

    main.main = drive


commercial._desktop_handler = observe
config.bind_service = bind
record("start", run=out.name, check_scope=SCOPE)
raise SystemExit(demo.run())
