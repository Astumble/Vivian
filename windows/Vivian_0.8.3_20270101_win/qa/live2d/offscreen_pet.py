"""Run from the isolated test version. No desktop, production account, devices or frame files."""

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import sys
import tempfile
from threading import Thread
import time
from unittest.mock import patch

ROOT = Path.cwd().resolve()
if ROOT.parent.name != "current_test_version" or ROOT.name != "Vivian_0.8.1_20261229_win":
    raise SystemExit("Run only from VivianLab/current_test_version/Vivian_0.8.1_20261229_win")
BASE = ROOT / ".scratch/0111-03"
BASE.mkdir(parents=True, exist_ok=True)
WORK = Path(tempfile.mkdtemp(dir=BASE))
sys.path[:0] = [str(ROOT / p) for p in (".", "app/src", "app", "harness/python/sdk/src")]
os.environ.update(
    QT_QPA_PLATFORM="offscreen", VIVIAN_HOME=str(WORK / "data"), FUSION_WORKSPACE=str(WORK),
)
os.environ.pop("FUSION_DESKTOP_SESSION", None)
os.environ.pop("VIVIAN_LIVE2D_SOFTWARE_COMPOSITE", None)

import numpy as np
from native_app.commercial import configure_renderer

# Use the real offscreen settings. This plugin cannot share the native Windows D3D surface.
os.environ.pop("QTWEBENGINE_CHROMIUM_FLAGS", None)
configure_renderer()
flags = os.environ["QTWEBENGINE_CHROMIUM_FLAGS"].split()
assert "--single-process" in flags and "--disable-gpu" not in flags
assert flags.count("--disable-gpu-compositing") == 1
print("offscreen-default", sys.platform, "WebGL enabled, GPU compositing disabled", flush=True)
os.environ["QTWEBENGINE_CHROMIUM_FLAGS"] += " --disable-background-networking --mute-audio"

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QImage
from PySide6.QtWebEngineCore import QWebEngineProfile
from PySide6.QtWebEngineWidgets import QWebEngineView
from PySide6.QtWidgets import QApplication
from native_app import inspector_feed
from native_app.director import Director
from native_app.js_console import LoggedPage
from native_app.live2d.room import Room
from native_app.pet_window import StageOnly, attach

UI = ROOT / "app/src/vivian_agent/ui/app"
MOTION_UI = Path(__file__).resolve().parents[2] / "app/src/vivian_agent/ui/app"
MODULES = {"interaction-quick.js", "interaction-live.js", "store.js", "api.js", "resource-paths.js", "composer.js"}
HTML = b"""<!doctype html><meta charset=utf-8><textarea id=chat-input></textarea><footer></footer>
<div id=view-interaction><div id=studio class=stage-tools style="width:302px"></div></div>
<script type=module>
import {quickControls} from "./interaction-quick.js";
import {emit} from "./store.js";
import {setDraft} from "./composer.js";
import "./live2d.js";
quickControls(document.querySelector("footer"));
const field = document.getElementById("chat-input");
window.insert = text => {
  field.focus();
  field.select();
  return document.execCommand("insertText", false, text);
};
window.clearField = () => setDraft(field,"");
window.sendField = () => {emit("agent-running"); setDraft(field,"");};
window.scene = note => emit("note-selected",note);
window.openStudio = async () => {
  const {consolePanel} = await import("./live2d.js");
  const {post} = await import("./api.js");
  window.paintStudio = consolePanel(document.querySelector("#studio"),
    (action, options) => post("/desktop/jingyu",{action,...options}), () => {});
};
</script>"""


class Composer(BaseHTTPRequestHandler):
    """Serve only the real composer modules. There is no chat or device service here."""

    def log_message(self, *args) -> None:
        pass

    def do_GET(self) -> None:
        name = self.path.removeprefix("/")
        if self.path == "/?shell=1":
            content, mime = HTML, "text/html"
        elif name in MODULES:
            content, mime = (UI / name).read_bytes(), "text/javascript"
        elif name in {"live2d.js", "live2d-motion.js"}:
            content, mime = (MOTION_UI / name).read_bytes(), "text/javascript"
        else:
            return self.send_error(404)
        self.send_response(200)
        self.send_header("Content-Type", mime + "; charset=utf-8")
        self.send_header("Content-Length", str(len(content)))
        self.end_headers()
        self.wfile.write(content)

    def do_POST(self) -> None:
        if self.path == "/desktop/jingyu":
            if self.headers.get("Origin") != f"http://127.0.0.1:{self.server.server_port}":
                return self.send_error(403)
            n = int(self.headers.get("Content-Length", "0"))
            if not 0 < n <= 48000:
                return self.send_error(400)
            data = json.loads(self.rfile.read(n))
            if data.get("action") != "v1" or data.get("op") not in {
                "motion.library", "motion.generate", "motion.preview", "motion.create", "motion.arrange",
                "motion.read", "motion.execute", "motion.stop", "motion.train", "motion.activate",
                "task.status", "model.calibrate", "state.get", "motion.pause", "motion.submissions"
            }:
                return self.send_error(403)
            reply = json.dumps(self.server.room.request(data)).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(reply)))
            self.end_headers()
            self.wfile.write(reply)
            return
        self.send_response(204)
        self.end_headers()


class LocalOnly(StageOnly):
    def __init__(self, parent, service: int, stage: int):
        super().__init__(parent, stage)
        self.service = service

    def interceptRequest(self, info) -> None:
        url = info.requestUrl()
        if url.scheme() == "http" and url.host() == "127.0.0.1" and url.port() == self.service:
            return
        super().interceptRequest(info)


def pump(seconds: float) -> None:
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        QApplication.processEvents()
        time.sleep(0.005)


def wait(test, label: str, timeout: float = 12) -> None:
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if test():
            return
        pump(0.02)
    raise AssertionError(label)


def js(view, code: str):
    result = []
    view.page().runJavaScript(code, result.append)
    wait(lambda: result, "JavaScript callback", 4)
    return result[0]


def pixels(view) -> np.ndarray:
    image = view.grab().toImage().convertToFormat(QImage.Format_RGBA8888)
    assert not image.isNull()
    rgba = np.frombuffer(image.constBits(), dtype=np.uint8).reshape(image.height(), image.width(), 4)
    assert (rgba[:, :, 3] > 64).sum() > 1000 and rgba[:, :, :3].std() > 5
    return rgba.copy()


def delta(left: np.ndarray, right: np.ndarray) -> int:
    return int(np.any(np.abs(left.astype(np.int16) - right) > 8, axis=2).sum())


def submit_from_workbench(room, main, director):
    """Use a disposable workbench. End at the model boundary without sending a request."""
    from unittest.mock import patch as boundary
    from vivian_agent.application.runtime import Job
    from vivian_agent.extensions.agents import engine, vivian
    from vivian_agent.workbench.api import WorkbenchService

    class OfflineBoundary(BaseException):
        pass

    def stop(*args, **kwargs):
        raise OfflineBoundary

    with boundary.dict(os.environ, LOCALAPPDATA=str(WORK / "local"),
                       VIVIAN_LEARNING_PROJECTS="", VIVIAN_SHARED_PROJECTS=""):
        wb = WorkbenchService(WORK / "project")
        try:
            wb.turns.motion = director
            wb.turns.live2d = room.tool(room)
            note = wb.create_note(dict(kind="chat", title="离屏检验"))["note"]["meta"]["id"]
            js(main, "scene(" + json.dumps(note) + "); true")
            assert js(main, 'insert("云朵为什么会飘？")')
            pump(.25)
            assert not room.stage.cues
            query = js(main, 'document.getElementById("chat-input").value.trim()')
            director.observe("private", "高度私密" + "甲"*200 + query, note=note)
            assert not room.stage.cues
            js(main, "sendField(); true")
            request = dict(agent="vivian", note_id=note, prompt=query, confirm=True, idempotency_key="synthetic")
            runtime = wb.turns.registry["vivian"][1]
            runtime.journal = None
            job = Job(runtime, request, "synthetic")
            # No turn storage or simulated model response. Exercise the real guard and local adapter.
            with boundary.object(engine, "execute", stop):
                try:
                    vivian.run(wb, job, request)
                except OfflineBoundary:
                    pass
                else:
                    raise AssertionError("expected the offline boundary")
            js(main, "clearField(); true")
            director.observe(job.state["turn_id"], query, note=note)
            return note, query
        finally:
            wb.turns.shutdown()


def verify_studio(room, main, motion: list) -> tuple[str, list]:
    """Drive only this isolated page's real console and the real localhost Room."""
    def click(name):
        selector = json.dumps("#" + name)
        wait(lambda: js(main, f"!!document.querySelector({selector} + ':enabled')?.getClientRects().length"), name, 4)
        js(main, f"document.querySelector({selector}).click(); true")

    def value(name):
        return js(main, f"document.getElementById('{name}')?.value || ''")

    def assign(name, value):
        js(main, f"""(()=>{{const f=document.getElementById('{name}'); f.value={json.dumps(value)};
                     f.dispatchEvent(new Event('input'));f.dispatchEvent(new Event('change'));return true}})()""")

    js(main, "openStudio(); true")
    click("live-tab-3")
    wait(lambda: value("motion-weight") == "bundled", "initial weights")
    click("motion-pause")
    wait(lambda: room.status()["motion_paused"], "pause response")
    assert js(main, 'insert("一段暂停期间的合成输入。")')
    pump(.4)
    assert not room.stage.cues
    js(main, "clearField()")
    click("motion-pause")
    wait(lambda: not room.status()["motion_paused"], "resume response")
    room.drafts.semantic = False
    director = Director(None, room)
    click("motion-submissions")
    wait(lambda: room.status()["motion_submissions"], "opt in to submitted input")
    count = len(motion)
    note, question = submit_from_workbench(room, main, director)
    wait(lambda: len(motion) > count, "submitted-only local response")
    pump(.2)
    assert len(motion) == count + 1 and motion[-1]["rendered"] and motion[-1]["frames"]
    assert not room.drafts.semantic
    js(main, "scene('lab-2'); true")
    director.observe("late", question, note=note)
    assert not room.stage.cues
    click("motion-submissions")
    wait(lambda: not room.status()["motion_submissions"], "revoke submitted input")
    director.observe("revoked", question, note="lab-2")
    assert not room.stage.cues and len(motion) == count + 1
    print("submitted_only", motion[-1]["frames"], "duplicate/private/stale/revoked", 0, flush=True)
    room.drafts.semantic = True
    count = len(motion)
    click("motion-generate")
    wait(lambda: len(motion) > count, "generation preview")
    assert motion[-1]["rendered"] == 1
    assign("motion-title", "合成片段甲")
    click("motion-save")
    wait(lambda: value("motion-asset").startswith("clip-"), "first clip")
    first = value("motion-asset")
    click("motion-add")
    for i in range(1, 16):
        assign("motion-position", i)
        assign("motion-value", round(.93*np.sin(i*np.pi/16), 3))
    assign("motion-title", "合成片段乙")
    click("motion-save")
    wait(lambda: value("motion-asset").startswith("clip-") and value("motion-asset") != first, "edited clip")
    second = value("motion-asset")
    assert room.call("motion.read", id=second)["source"] == "authored"
    click("motion-add")
    assign("motion-sequence-title", "合成编排")
    click("motion-arrange")
    wait(lambda: value("motion-asset").startswith("sequence-"), "sequence saved")
    seq = room.call("motion.read", id=value("motion-asset"))
    assert [row["clip"] for row in seq["items"]] == [first, second]
    count = len(motion)
    click("motion-play")
    wait(lambda: len(motion) > count, "arrangement receipt")
    assert motion[-1]["rendered"] == 1
    click("motion-halt")
    js(main, "document.querySelector('.motion-stack summary').click(); true")
    overflow = js(main, """(()=>{
      const panel=document.querySelector('.motion-stack'), edge=panel.getBoundingClientRect().right;
      return JSON.stringify([...panel.querySelectorAll('*')].filter(n=>n.getBoundingClientRect().right>edge+1)
        .map(n=>[n.id||n.className||n.tagName,n.clientWidth,Math.round(n.getBoundingClientRect().right-edge)]).slice(0,12));
    })()""")
    assert overflow == "[]", overflow
    assign("motion-example", second)
    click("motion-train")
    wait(lambda: value("motion-weight").startswith("gen-"), "trained candidate", 30)
    assert room.call("motion.library")["active"] == "bundled"
    key = value("motion-weight")
    click("motion-activate")
    wait(lambda: room.call("motion.library")["active"] == key, "candidate activation")
    info = room.call("motion.library")["info"]
    assert info["authored"] == 1 and info["authored_loss"] < info["initial_authored"]
    print("studio", len(seq["items"]), "steps", info["steps"], "validation", info["validation"],
          "MSE", info["initial_authored"],
          info["authored_loss"], "grad", info["grad"], flush=True)
    room.call("motion.activate", id="bundled")
    return key, room.call("motion.read", id=second)["signal"]


def compare(room, main, results: list, motion: list, key: str, signal: list) -> None:
    """Start each case on a fresh model and advance equal clocks. Never inject poses or pixels."""
    from types import SimpleNamespace
    from native_app.live2d import stage
    from PySide6.QtWebEngineCore import QWebEngineScript

    view = room.pet.view
    epoch_ms = int(time.time() / 4.13) * 4130 + 1200
    clock = SimpleNamespace(time=lambda: epoch_ms / 1000, monotonic=time.monotonic)
    starts, ends = [], []
    script = QWebEngineScript()
    script.setWorldId(QWebEngineScript.MainWorld)
    script.setInjectionPoint(QWebEngineScript.DocumentCreation)
    script.setSourceCode("""
        const raf = window.requestAnimationFrame.bind(window);
        // Keep the actual renderer. Gate only its animation clock at frame 12 and frame 42.
        let stamp=1000;
        window.ticks=0;
        window.readbacks=[];
        window.timeOffset=0;
        Date.now=()=>%d+Math.min(timeOffset,Math.max(0,ticks-11)*30);
        performance.now=()=>stamp;
        window.requestAnimationFrame=callback=>raf(function deliver(){
            if(ticks>=12+timeOffset/30)return raf(deliver);
            stamp+=30;
            callback(stamp);
        });
        document.addEventListener('readystatechange',()=>{
            if(document.readyState!=='interactive'||!window.PIXI)return;
            const proto=PIXI.Application.prototype, draw=proto.render;
            proto.render=function(){
                const core=this.stage.children[0]?.internalModel?.coreModel;
                // Independently sample the actual getter after a write in each controlled draw.
                let x, written=false;
                const set=core?.setParameterValueById, get=core?.getParameterValueById;
                if(core && ticks>=12){
                    core.setParameterValueById=function(id,...args){
                        if(id==="AngleX"||id==="ParamAngleX")written=true;
                        return set.call(this,id,...args);
                    };
                    core.getParameterValueById=function(id,...args){
                        const value=get.call(this,id,...args);
                        if(written && (id==="AngleX"||id==="ParamAngleX")){
                            x=Math.round(value*1000)/1000;
                            written=false;
                        }
                        return value;
                    };
                }
                const result=draw.call(this);
                if(core && ticks>=12){
                    core.getParameterValueById=get;
                    core.setParameterValueById=set;
                    if(Number.isFinite(x))readbacks.push(x);
                }
                ++ticks;
                return result;
            };
        });
    """ % epoch_ms)
    scripts = view.page().scripts()
    scripts.insert(script)
    try:
        with patch.object(stage, "time", clock):
            for text, expected in (("", None), ("小车测试顺利通过了！", 3),
                                   ("想到下周的比赛有点担心。", 5), ("云层为什么会变色？", 1),
                                   ("我们的新实验为什么这么顺利呢？！", 1),
                                   (None, "bundled"), (None, key)):
                js(main, "clearField()")
                room.stage.load(room.stage.profile)
                wait(lambda: js(view, "window.ticks===12 && timeOffset===0"), "initial frame", 18)
                pump(0.15)
                starts.append(pixels(view))
                count = len(results)
                count_m = len(motion)
                if text is None:
                    room.call("motion.activate", id=expected)
                    generated = room.call("motion.generate", signal=signal, duration=1.8, play=True)
                    assert generated["generator"] == expected and generated["started"] == epoch_ms/1000
                    print("mid_angle", round(generated["frames"][8]["values"]["AngleX"], 4), flush=True)
                    pump(.12)
                    assert len(motion) == count_m
                if text:
                    assert js(main, "insert(" + json.dumps(text) + ")")
                    wait(lambda: room.stage.cues.get("draft", {}).get("receipt"), "no semantic cue")
                    cue = room.stage.cues["draft"]
                    assert cue["action"] == expected and len(cue["frames"]) > 2
                    assert cue["started"] == epoch_ms / 1000
                    pump(0.12)
                    assert len(results) == count
                js(view, "timeOffset=900")
                wait(lambda: js(view, "window.ticks===42"), "comparison frame")
                pump(0.15)
                if text:
                    wait(lambda: len(results) > count, "missing receipt", 4)
                    assert results[count:] == [(expected, 1)]
                else:
                    assert len(results) == count
                if expected is not None:
                    opid = (generated if text is None else cue)["opid"]
                    wait(lambda: len(motion) > count_m, "native receipt", 4)
                    (observed,) = motion[count_m:]
                    assert observed["opid"] == opid and observed["rendered"] == 1
                    n = observed["frames"]
                    assert 1 <= n <= 8
                    angles = json.loads(js(view, "JSON.stringify(readbacks)"))
                    lo, hi = observed["xmin"], observed["xmax"]
                    assert any(min(angles[j:j+n]) == lo and max(angles[j:j+n]) == hi
                               for j in range(len(angles)-n+1)), (n, lo, hi, len(angles))
                    print("native_window", n, lo, hi, flush=True)
                ends.append(pixels(view))
                print("comparison", expected if expected != key else "trained", "start_delta", delta(starts[0], starts[-1]),
                      "exact", np.array_equal(starts[0], starts[-1]),
                      "vs_clock", delta(ends[0], ends[-1]), "vs_own", delta(starts[-1], ends[-1]), flush=True)
            differences = [delta(a, b) for i, a in enumerate(ends) for b in ends[i+1:]]
            print("pairwise", differences, flush=True)
            print("same_category", delta(ends[3], ends[4]), flush=True)
            print("weight_only", delta(ends[-2], ends[-1]), flush=True)
            assert min(differences) > 100
            assert all(np.array_equal(starts[0], s) for s in starts)
    finally:
        js(main, "clearField()")
        scripts.remove(script)
        room.stage.load(room.stage.profile)
        wait(lambda: room.status()["ready"], "normal clock did not resume", 20)


def mirror(room, main, results: list) -> None:
    def client():
        return room.status()["clients"].get("pet", {})

    main.resize(720, 900)
    js(main, """window.panel=document.createElement("iframe");
      panel.width=570; panel.height=690;
      panel.sandbox="allow-scripts allow-same-origin";
      panel.src="http://127.0.0.1:%d/pet.html";
      document.body.prepend(panel); true""" % room.port)
    wait(lambda: client().get("source") == "shared", "larger panel did not feed pet", 20)
    before = pixels(room.pet.view)
    count = len(results)
    assert js(main, 'insert("小风车为什么转动？")')
    wait(lambda: len(results) > count, "no shared receipt", 5)
    assert results[count:] == [(1, 1)]
    pump(0.7)
    diff = delta(before, pixels(room.pet.view))
    shared = client()
    print("shared", shared["receivedFrames"], shared["transferred"], diff, flush=True)
    assert shared["source"] == "shared" and diff > 100
    js(main, "clearField(); panel.remove(); true")
    wait(lambda: client().get("source") == "core"
         and client()["coreFrames"] > shared["coreFrames"], "pet did not resume")
    print("resumed", client()["coreFrames"], flush=True)


def submit(room, main, results: list) -> None:
    director = Director(None, room)
    count = len(results)
    text = "为什么湖水会有波纹？"
    rev = room.drafts.revision
    assert js(main, "insert(" + json.dumps(text) + "); sendField(); true")
    assert room.drafts.revision == rev + 2
    director.observe("fast", text)
    wait(lambda: len(results) > count, "fast submit")
    assert results[count:] == [(1, 1)]
    print("fast", results[-1], flush=True)
    js(main, "clearField()")
    room.call("motion.perform", scene="greet")
    wait(lambda: len(results) > count + 1, "direct motion")
    assert results[-1] == (0, 1)
    print("direct", results[-1], flush=True)
    room.call("motion.stop")


def exercise(room, main, results: list, motion: list) -> None:
    def client():
        return room.status()["clients"].get("pet", {})

    wait(lambda: room.pet and room.status()["ready"], "no pet frames", 25)
    view = room.pet.view
    assert view.isVisible() and view.windowTitle() == "VivianAgent · 桌宠舞台"
    assert js(main, "typeof insert") == "function"
    assert room.brain.weights is not None and room.brain.info["default"] == "network"
    before = client()["frames"]
    initial = pixels(view)
    wait(lambda: client().get("frames", 0) > before, "idle stalled")
    changed = delta(initial, pixels(view))
    print("idle", initial.shape[:2], before, client()["frames"], changed, flush=True)
    assert changed > 100
    assert js(main, 'insert("纸桥实验终于成功了！")')
    wait(lambda: room.stage.cues.get("draft", {}).get("receipt"), "no semantic cue")
    cue = room.stage.cues["draft"]
    print("cue", cue["action"], len(cue["frames"]), flush=True)
    wait(lambda: results, "no result", 5)
    print("result", results[-1], flush=True)
    assert results == [(3, 1)]
    assert room.drafts.model.encoder is not None
    rev = room.drafts.revision
    js(main, "sendField(); true")
    Director(None, room).observe("promote", "纸桥实验终于成功了！")
    pump(.25)
    assert room.drafts.revision == rev and results == [(3, 1)]
    assert room.stage.cues["draft"]["opid"] == cue["opid"]
    room.call("motion.stop")
    submit(room, main, results)
    mirror(room, main, results)
    assert "frames" not in motion[-1] and motion[-1]["rendered"]
    key, signal = verify_studio(room, main, motion)
    compare(room, main, results, motion, key, signal)
    print("PASS", len(results), "stage", len(motion), "motion", flush=True)


def main() -> None:
    QApplication.setAttribute(Qt.AA_ShareOpenGLContexts)
    app = QApplication(["vivian-offscreen", "-platform", "offscreen"])
    if app.platformName() != "offscreen":
        raise SystemExit("offscreen only")
    app.setQuitOnLastWindowClosed(False)
    profile = QWebEngineProfile.defaultProfile()
    if not profile.isOffTheRecord():
        raise SystemExit("in-memory WebEngine profile required")
    profile.setCachePath(str(WORK / "cache"))
    profile.setPersistentStoragePath(str(WORK / "store"))
    room = app.vivian_room = Room(WORK)
    attach(app, room)
    service = ThreadingHTTPServer(("127.0.0.1", 0), Composer)
    service.room = room
    Thread(target=service.serve_forever, daemon=True).start()
    results = []
    motion = []
    parents, sources = {}, set()

    def collect(channel, phase, **fields):
        if (channel, phase) == ("affect", "update"):
            sources.add(fields["opid"])
        if (channel, phase) == ("motion", "step") and fields.get("parent"):
            parents[fields["opid"]] = fields["parent"]
        if (channel, phase) == ("motion", "result"):
            motion.append(fields)
        if (channel, phase) == ("stage", "result"):
            results.append((fields["action"], fields["rendered"]))

    main_view = QWebEngineView()
    with patch.object(inspector_feed, "sample", collect):
        try:
            room.call("runtime.start")
            room.call("pet.set", enabled=True)
            page = LoggedPage("main", main_view)
            guard = LocalOnly(page, service.server_port, room.port)
            page.setUrlRequestInterceptor(guard)
            main_view.setPage(page)
            main_view.setUrl(QUrl(f"http://127.0.0.1:{service.server_port}/?shell=1"))
            main_view.show()
            exercise(room, main_view, results, motion)
            linked = sum(item["rendered"] and parents.get(item["opid"]) in sources for item in motion)
            print("linked_emotion_and_draw", linked, flush=True)
            assert linked >= 3
        finally:
            main_view.close()
            main_view.deleteLater()
            if room.pet:
                room.pet.close()
            pump(0.2)
            room.close()
            service.shutdown()
            service.server_close()
            pump(0.2)


if __name__ == "__main__":
    main()
