"""Real Qt controls, synthetic audio packets, deterministic local transcript. No real devices."""

import json
import os
from pathlib import Path
from contextlib import ExitStack
import sys
import time
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / p) for p in (".", "app", "app/src", "harness/python/sdk/src")]
edges = "--edges" in sys.argv
if edges:
    sys.argv.remove("--edges")
narrow = "--narrow" in sys.argv
if narrow:
    sys.argv.remove("--narrow")
asr = "--asr" in sys.argv
if asr:
    sys.argv.remove("--asr")
out = ROOT / "reports/interaction" / time.strftime("controls-%Y%m%d-%H%M%S")
out.mkdir(parents=True)
os.environ.update(
    VIVIAN_HOME=str(out / "data"),
    FUSION_WORKSPACE=str(out / "work"),
    VIVIAN_FLOW_WINDOW="1",
    VIVIAN_API_KEY="",
    VIVIAN_LEARN="0",
    VIVIAN_BASE_URL="http://127.0.0.1:1",
    QTWEBENGINE_CHROMIUM_FLAGS="--no-proxy-server --single-process --disable-background-timer-throttling --disable-renderer-backgrounding",
)
for key in (
    "VIVIAN_TARGET_PROJECT",
    "VIVIAN_SHARED_PROJECTS",
    "VIVIAN_LEARNING_PROJECTS",
    "M9_JS_AFTER_LOAD",
    "VIVIAN_LIVE2D_PREVIEW",
):
    os.environ.pop(key, None)
from native_app import commercial, personal
from native_app.interaction import capture
from native_app.interaction.audio import read_wav, resample
from native_app.interaction.models import LocalModels
from native_app.interaction.indicator import Indicator
from vivian_agent import config
from PySide6.QtWidgets import QApplication
from PySide6.QtCore import QTimer, Qt

personal.PROFILE = out / "profile.json"
rate, pcm = read_wav(ROOT / "reports/gsv_training/samples/fixture-01.wav")
samples = resample(pcm, rate, 16000)


def packets(index, stop, enabled, trace):
    trace("Start")
    for pos in range(0, len(samples) - 320, 320):
        if stop.is_set() or not enabled():
            return
        yield samples[pos : pos + 320]
    while enabled() and not stop.wait(0.01):
        yield None
    trace("Close")


def drive(room):
    from native_app.main import ShellController
    from native_app.pet_window import attach

    QApplication.setAttribute(Qt.ApplicationAttribute.AA_ShareOpenGLContexts)
    app = QApplication(sys.argv)
    app.vivian_room = room
    indicator = Indicator(room.interaction_host)
    app.aboutToQuit.connect(indicator.shutdown)
    attach(app, room)
    shell = ShellController(app)
    win = shell.main
    win.setAttribute(Qt.WA_ShowWithoutActivating)
    win.setWindowFlag(Qt.WindowStaysOnBottomHint)
    win.setWindowFlag(Qt.Tool)
    shell.start()
    win.resize(720 if narrow else 1150, 790)
    page = win.page
    timer = QTimer(shell)
    start = time.monotonic()
    iteration = 0
    length = 0
    done = 1
    step = "init"
    pending = False

    def finish(ok):
        nonlocal done
        done = 0 if ok else 1
        timer.stop()
        win.view.grab().save(str(out / "end.png"))
        win.close()
        QTimer.singleShot(800, app.quit)

    def check():
        nonlocal pending
        if time.monotonic() - start > 180:
            print("timeout", step, iteration, flush=True)
            return finish(False)
        if not shell.page_initialized or pending:
            return
        pending = True
        page.runJavaScript(
            """(()=>{
          const box=document.querySelector(".voice-dock"),input=document.getElementById("chat-input");
          if(!box)return "";
          return JSON.stringify({edges:box.dataset.edge||"",visible:!!input.getClientRects().length,characters:input.value.length,
            message:box.querySelector(".voice-info").textContent,
            preview:!box.querySelector(".voice-result").hidden,
            buttons:[...box.querySelectorAll(".voice-tools button")].map(b=>[b.innerText,b.offsetWidth,b.scrollWidth]),
            width:box.offsetWidth,overflow:box.scrollWidth-box.clientWidth});
        })()""",
            observed,
        )

    def observed(data):
        nonlocal pending, iteration, step, length
        pending = False
        if not data or not timer.isActive():
            return
        row = json.loads(data)
        session = room.interaction_host.live
        meter = session.listener.meter() if session else {}

        def log():
            with (out / "observations.jsonl").open("a", encoding="utf8") as stream:
                print(
                    json.dumps(
                        dict(
                            step=step,
                            iteration=iteration,
                            row=row,
                            events=meter.get("events"),
                            elapsed=round(time.monotonic() - start, 3),
                            dpr=win.devicePixelRatioF(),
                            model=session.models.recognizer if session else None,
                            asr_ms=meter.get("asr_ms"),
                        ),
                        ensure_ascii=False,
                    ),
                    file=stream,
                )

        def key(event):
            page.runJavaScript("window.dispatchEvent(new KeyboardEvent('" + event + "',{key:'F9'}))")

        def click():
            page.runJavaScript("document.querySelector('.voice-tools button').click()")

        if edges and step == "begin" and row["visible"]:
            step = "edge_checks"
            page.runJavaScript("""(async()=>{
              const box=document.querySelector('.voice-dock'), input=document.querySelector('#chat-input');
              const [record,live,face,stop]=box.querySelectorAll('.voice-tools button');
              const preview=box.querySelector('.voice-result');
              const check=async fn=>{
                for(let i=0;i<160;i++){
                  if(fn())return;
                  await new Promise(ok=>setTimeout(ok,50));
                }
                throw Error('timeout '+fn.toString())
              };
              const edit=value=>{input.value=value; input.dispatchEvent(new Event('input'))};
              const mic=()=>!box.querySelector('meter').hidden;
              const say=(kind,repeat=false)=>window.dispatchEvent(new KeyboardEvent(kind,{key:"F9",repeat}));
              let n=0;
              try{
                for(let j=0;j<3;j++){
                  edit("甲乙");
                  record.click(); await check(mic); edit("甲新增乙"); record.click();
                  await check(()=>!preview.hidden);
                  if(input.value!=="甲新增乙")throw Error("draft");
                  input.setSelectionRange(1,1);
                  preview.querySelector('button').click();
                  await check(()=>preview.hidden);
                  if(input.value!=="甲测试新增乙")throw Error("insertion");
                  n++;
                  say("keydown");await check(mic);say("keydown",true);
                  input.dispatchEvent(new CompositionEvent("compositionstart"));
                  say("keyup");await check(()=>!preview.hidden);
                  if(input.value!=="甲测试新增乙")throw Error("ime");
                  preview.querySelectorAll("button")[1].click();
                  input.dispatchEvent(new CompositionEvent("compositionend"));
                  await check(()=>preview.hidden);
                  n++;
                  edit("");say("keydown");await check(mic);say("keydown",true);
                  window.dispatchEvent(new Event("blur"));
                  await check(()=>input.value.length>0);
                  say("keyup");
                  if(input.value!=="测试")throw Error("release");
                  n++;
                  edit("");record.click();await check(mic);
                  document.querySelector(".new-chat").click();await check(()=>!mic());
                  if(input.value||!preview.hidden)throw Error("switch");
                  n++;
                  live.click();await check(()=>document.querySelector(".voice-ask[open]"));
                  const dialog=document.querySelector(".voice-ask[open]");
                  if([...dialog.querySelectorAll("input")].some(f=>f.checked))throw Error("defaults");
                  dialog.querySelector("button").click();
                  await check(()=>!dialog.isConnected);
                  if(mic()||face.getAttribute("aria-pressed")==="true")throw Error("camera");
                  n++;
                }
                stop.click();
                box.dataset.edge="pass-"+n;
              }catch(e){stop.click();box.dataset.edge="failed-"+n+"-"+e.message;}
            })()""")
            return
        if step == "edge_checks":
            result = row.get("edges", "")
            if result:
                log()
                print("edges", result, flush=True)
                return finish(result == "pass-15")
            return
        if step == "init":
            log()
            print("tray", room.interaction_host.protected, flush=True)
            page.runJavaScript("document.querySelector('.new-chat').click()")
            step = "begin"
        elif step == "begin" and row["visible"]:
            if iteration == 0:
                win.view.grab().save(str(out / "initial.png"))
            if iteration == 20:
                page.runJavaScript("document.querySelector('.voice-stop').click()")
                step = "stop"
                return
            log()
            if iteration < 10:
                click()
            else:
                key("keydown")
            step = "capture"
        elif step == "capture" and meter.get("samples", 0) > len(samples) - 640 and meter.get("open"):
            log()
            if iteration == 0:
                win.view.grab().save(str(out / "capture.png"))
            if iteration < 10:
                click()
            else:
                key("keyup")
            step = "return"
        elif step == "return" and row["characters"] > length * iteration:
            log()
            if iteration == 0:
                length = row["characters"]
            if (
                row["characters"] != length * (iteration + 1)
                or row["preview"]
                or session.flags["auto_send"]
            ):
                return finish(False)
            iteration += 1
            step = "begin"
        elif step == "stop" and meter.get("mode") == "off" and not session.controls.token:
            log()
            print("completed", iteration, flush=True)
            return finish(all(w and w >= s for _, w, s in row["buttons"]) and row["overflow"] <= 1)
        elif meter.get("error"):
            log()
            print(meter, flush=True)
            finish(False)

    timer.timeout.connect(check)
    timer.start(110)
    app.exec()
    return done


bind = config.bind_service


def install(port):
    bind(port)
    from native_app import main

    main.main = drive


if __name__ == "__main__":
    config.bind_service = install
    print(out, flush=True)
    with ExitStack() as stack:
        stack.enter_context(patch.object(capture, "packets", packets))
        lease = capture.lease
        stack.enter_context(patch.object(capture, "lease", lambda kind: lease("qa-controls-" + kind)))
        if not asr:
            stack.enter_context(patch.object(LocalModels, "prepare_asr", lambda *a: None))
            stack.enter_context(patch.object(LocalModels, "transcribe", lambda *a, **kw: "测试"))
        raise SystemExit(commercial.run())
