"""Run the actual desktop service, main page and Qt pet against a fresh local workspace."""

import argparse
import ctypes
import json
import os
from pathlib import Path
import sys
import time
import traceback

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / p) for p in (".", "app", "app/src", "harness/python/sdk/src")]
parser = argparse.ArgumentParser()
parser.add_argument("--seconds", type=int, default=12)
parser.add_argument("--single", action="store_true")
parser.add_argument(
    "--quality",
    type=int,
    choices=(2048, 4096, 8192),
    help="capture a fixed idle pose in the isolated stage for pixel comparison",
)
parser.add_argument("--attention", action="store_true")
parser.add_argument("--sample", action="store_true")
parser.add_argument("--sample-source", default="assembly")
parser.add_argument("--bench", action="store_true")
parser.add_argument(
    "--native", action="store_true", help="use commercial.run's normal Chromium flags"
)
parser.add_argument("--name", default=time.strftime("run-%Y%m%d-%H%M%S"))
options = parser.parse_args()
if options.bench and options.native:
    parser.error("choose the normal window or the background benchmark")
out = ROOT / "reports/live2d" / options.name
out.mkdir(parents=True, exist_ok=False)
work = out / "workspace"
if options.sample:
    import shutil

    source = (
        ROOT / "reports/live2d" / options.sample_source / "workspace/VivianLive2D/characters/sample"
    )
    shutil.copytree(source, work / "VivianLive2D/characters/sample")
os.environ.update(
    VIVIAN_HOME=str(out / "data"),
    FUSION_WORKSPACE=str(work),
    VIVIAN_FLOW_WINDOW="1",
    VIVIAN_LEARN="0",
    DEEPSEEK_BASE_URL="http://127.0.0.1:1",
    QTWEBENGINE_CHROMIUM_FLAGS="--no-proxy-server --single-process "
    "--disable-backgrounding-occluded-windows --disable-features=CalculateNativeWinOcclusion "
    "--disable-renderer-backgrounding --disable-background-timer-throttling",
)
if options.native:
    os.environ.pop("QTWEBENGINE_CHROMIUM_FLAGS", None)
sys.argv = [sys.argv[0]]
from native_app import commercial
from native_app import personal

personal.PROFILE = work / "test-profile.json"
from vivian_agent import config
from PySide6.QtCore import QTimer, Qt
from PySide6.QtWidgets import QApplication


def rss():
    class Memory(ctypes.Structure):
        _fields_ = [
            ("cb", ctypes.c_uint),
            ("faults", ctypes.c_uint),
            ("peak", ctypes.c_size_t),
            ("current", ctypes.c_size_t),
            ("other", ctypes.c_size_t * 8),
        ]

    mem = Memory()
    if not ctypes.windll.psapi.GetProcessMemoryInfo(
        ctypes.c_void_p(-1), ctypes.byref(mem), ctypes.sizeof(mem)
    ):
        raise OSError("GetProcessMemoryInfo")
    return round(mem.current / 1048576, 1)


def log(**data):
    with (out / "observations.jsonl").open("a", encoding="utf8") as stream:
        print(json.dumps(dict(at=time.time(), **data), ensure_ascii=False), file=stream)


class Probe:
    def __init__(self, controller, room):
        self.shell, self.room = controller, room
        self.init = self.previous = time.monotonic()
        self.cpu = time.process_time()
        self.start = None
        self.opened = self.clicked = False
        self.console_ok = False
        self.quality_set = False
        self.actions = set()
        self.result = 1
        self.timer = QTimer(controller)
        self.timer.timeout.connect(self.tick)
        self.timer.start(250 if options.attention else 500)

    def frame_trace(self):
        # Only the isolated benchmark receives this read-only Cubism sampler.
        for frame in self.shell.main.page.mainFrame().children():
            if frame.url().port() != self.room.stage.port:
                continue
            frame.runJavaScript(
                """
            (()=>{
              if(!window.vivianTrace){
                const list=[], render=PIXI.Renderer.prototype.render, end=Date.now()+97000;
                let angle=0, attached=false;
                PIXI.Renderer.prototype.render=function(stage,...args){
                  const core=stage.children[0]?.internalModel?.coreModel;
                  if(core&&!attached){
                    attached=true;
                    const apply=core.setParameterValueById;
                    core.setParameterValueById=function(id,value,...args){
                      const r=apply.call(this,id,value,...args);
                      if(id==="AngleX"||id==="ParamAngleX")angle=+this.getParameterValueById(id).toFixed(3);
                      return r;
                    };
                  }
                  const result=render.call(this,stage,...args);
                  if(core&&Date.now()<end)list.push([Date.now(),angle]);
                  return result;
                };
                window.vivianTrace=list;
              }
              return JSON.stringify(window.vivianTrace.splice(0));
            })()""",
                0,
                lambda rows: log(draws=json.loads(rows)) if rows and rows != "[]" else None,
            )

    def click(self, selector):
        self.shell.main.page.runJavaScript(
            "document.querySelector(" + json.dumps(selector) + ")?.click()"
        )
        log(click=selector)

    def capture(self, name):
        panel = self.shell.main.view.grab()
        panel.save(str(out / (name + "-panel.png")))
        panel.scaledToWidth(980, Qt.SmoothTransformation).save(str(out / (name + "-small.png")))
        if self.room.pet:
            self.room.pet.view.grab().save(str(out / (name + "-pet.png")))

    def finish(self, success):
        self.timer.stop()
        self.result = 0 if success else 1
        self.capture("end")
        self.shell.main.close()

    def tick(self):
        try:
            self.step()
        except Exception:
            traceback.print_exc()
            self.finish(False)

    def step(self):
        now = time.monotonic()
        state = self.room.call("state.get")
        clients = state["clients"]
        elapsed = now - self.start if self.start else None
        if options.attention and elapsed is not None and elapsed < 98:
            self.frame_trace()
        if now - self.previous >= (0.65 if options.bench else 1):
            cpu = time.process_time()
            log(
                seconds=elapsed,
                rssMB=rss(),
                minimized=self.shell.main.isMinimized(),
                cpu_pct=round(100 * (cpu - self.cpu) / (now - self.previous) / os.cpu_count(), 2),
                **state,
            )
            self.cpu, self.previous = cpu, now
        if self.start is None:
            if now - self.init > 45:
                return self.finish(False)
            if not self.opened and self.shell.page_initialized and now - self.init > 3:
                self.click('[data-view="interaction"]')
                self.opened = True
            if options.quality and self.opened and state["running"] and not self.quality_set:
                host = self.room.interaction_host
                assert host.request(dict(version=1, op="runtime.start", args={}))["ok"]
                response = host.request(
                    dict(
                        version=1,
                        op="display.set",
                        args=dict(quality=options.quality, smooth=True, semantic=True),
                    )
                )
                if not response["ok"]:
                    log(quality_refused=response.get("error"))
                    return self.finish(False)
                self.quality_set = True
                return
            if options.quality and clients.get("panel", {}).get("quality") != options.quality:
                return
            # The HTTP stage can be active before the Qt page installs the pet button.
            # Wait for a rendered panel. A retry after a blind click could turn the pet off.
            if (
                not options.single
                and self.opened
                and state["running"]
                and not self.clicked
                and clients.get("panel", {}).get("frames", 0) > 1
            ):
                self.click("#stage-pet")
                self.clicked = True
            if all(
                clients.get(k, {}).get("frames", 0) > 1
                for k in (("panel",) if options.single else ("panel", "pet"))
            ):
                self.start = now
                print("READY", out, flush=True)
                self.capture("ready")
                if options.quality:
                    for frame in self.shell.main.page.mainFrame().children():
                        if frame.url().port() == self.room.stage.port:
                            frame.runJavaScript(
                                "Date.now=()=>1700000000400; true;",
                                0,
                                lambda ok: log(fixed_clock=bool(ok)),
                            )
                    self.shell.main.page.runJavaScript(
                        """JSON.stringify([...document.querySelectorAll('iframe')].map(i=>{
                        const b=i.getBoundingClientRect();return [b.x,b.y,b.width,b.height,devicePixelRatio]})
                        .filter(b=>b[2]&&b[3]))""",
                        lambda boxes: log(boxes=json.loads(boxes or "[]")),
                    )
                if options.bench and not options.single:
                    self.room.pet.place(self.shell.main.pos())
            return
        if elapsed >= options.seconds:
            log(finished=elapsed)
            return self.finish(not options.sample or self.console_ok)
        if options.attention:
            count = int(max(0, elapsed - 2) // 3)
            if count < 31:
                phase = max(0, elapsed - 2) % 3
                if elapsed < 2:
                    return
                key = (count, "start" if phase < 1 else "text" if phase < 2 else "clear")
                if key not in self.actions:
                    self.actions.add(key)
                    js = {
                        "start": "input.dispatchEvent(new CompositionEvent('compositionstart'))",
                        "text": "input.value='新的测试完成了';input.dispatchEvent(new CompositionEvent('compositionend'))",
                        "clear": "input.value='';input.dispatchEvent(new Event('input'))",
                    }[key[1]]
                    self.shell.main.page.runJavaScript(
                        "(()=>{const fired=Date.now(),input=document.getElementById('chat-input');"
                        + js
                        + ";return fired;})()",
                        lambda stamp, action=key: log(
                            cue=action[1], iteration=action[0], fired=stamp
                        ),
                    )
                return
        if options.quality:
            return
        if options.attention:
            elapsed -= 95
        if options.sample:
            self.verify_panel(elapsed, state)
            return
        for second, op, args in timeline(options.seconds):
            if elapsed >= second and second not in self.actions:
                self.actions.add(second)
                if op == "capture":
                    self.capture("greet")
                    continue
                before = time.perf_counter()
                result = self.room.call(op, **args)
                log(
                    op=op,
                    args=args,
                    latency_ms=1000 * (time.perf_counter() - before),
                    seq=result["seq"],
                    decision=result.get("decision"),
                    suppressed=result.get("suppressed", False),
                )

    def verify_panel(self, elapsed, state):
        for sec, action in [
            (1, "#live-greet"),
            (2, "motion"),
            (3, "#live-tab-2"),
            (4, "#live-train"),
            (7, "training"),
            (8, "#live-tab-1"),
            (10, "studio"),
            (11, "#live-preview"),
            (17, "preview"),
            (18, "#live-tab-0"),
            (19, "#live-think"),
            (20, "thinking"),
            (21, "#live-stop"),
            (22, "#live-fish"),
            (30, "fish"),
            (31, "console"),
            (32, "#live-submit"),
            (34, "inspect"),
        ]:
            if elapsed >= sec and sec not in self.actions:
                self.actions.add(sec)
                if action.startswith("#"):
                    self.click(action)
                    continue
                if action == "console":
                    self.shell.main.page.runJavaScript("""
                        (()=>{const selector=document.getElementById('live-api');
                          selector.closest('details').open=true;
                          selector.scrollIntoView({block:'center'});})()""")
                    continue
                if action == "inspect":
                    self.shell.main.page.runJavaScript(
                        """
                        document.querySelector('#live-submit + pre').textContent.includes('"running": true')
                    """,
                        self.checked_console,
                    )
                self.capture(action)
                log(capture=action, state=state)
                if action in ("preview", "training", "fish"):
                    self.shell.main.page.runJavaScript(
                        "document.querySelector('.live-result').textContent",
                        lambda text, page=action: log(page=page, notice=text),
                    )
                if action in ("preview", "thinking", "fish"):
                    target = "fish" if action == "fish" else "sample"
                    assert all(
                        state["clients"].get(k, {}).get("model") == target for k in ("pet", "panel")
                    )
                    assert all(
                        c["frames"] > 1 and not c["error"] for c in state["clients"].values()
                    )
                if action == "training":
                    assert self.room.call("training.history")["active"]["id"] in {
                        item.get("result", {}).get("id")
                        for item in self.room.call("task.list")["tasks"]
                        if item["op"] == "training.start" and item["status"] == "done"
                    }

    def checked_console(self, ok):
        self.console_ok = bool(ok)
        log(console_verified=self.console_ok)


def timeline(length):
    for offset in range(0, length, 600):
        for second, scene in [
            (1, "greet"),
            (5, "think"),
            (9, "work"),
            (13, "success"),
            (17, "failure"),
            (21, "comfort"),
            (25, "greet"),
            (26, "greet"),
            (30, "quiet"),
            (35, "idle"),
        ]:
            yield offset + second, "motion.perform", dict(scene=scene)
        if offset == 0:
            yield 2, "capture", {}
        yield offset + 3, "motion.stop", {}
        yield (
            offset + 39,
            "motion.perform",
            dict(scene="success", text="终于做完了……但我一点也高兴不起来"),
        )
        yield (
            offset + 43,
            "speech.sync",
            dict(
                turn="speech" + str(offset),
                duration=5,
                envelope=[0, 0.9, 0.2, 0.75, 0, 0.55, 0.4, 0],
            ),
        )
        yield offset + 45, "motion.stop", dict(turn="speech" + str(offset))


def drive(room):
    from native_app.main import ShellController
    from native_app.pet_window import attach

    QApplication.setAttribute(Qt.ApplicationAttribute.AA_ShareOpenGLContexts)
    app = QApplication(sys.argv)
    app.setApplicationName("Vivian-Live2D-Probe")
    if options.bench:
        from native_app import pet_window

        pet_window.FLAGS = Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnBottomHint
    app.vivian_room = room
    attach(app, room)
    shell = ShellController(app)
    if options.bench:
        shell.main.setWindowFlag(Qt.Tool)
        shell.main.setWindowFlag(Qt.WindowStaysOnBottomHint)
        shell.main.setAttribute(Qt.WA_ShowWithoutActivating)
    shell.start()
    log(
        native_flags=options.native, background_bench=options.bench, planned_seconds=options.seconds
    )
    shell.main.resize(1120, 750)
    shell.main.move(15, 15)
    if not options.bench:
        shell.main.raise_()
    QTimer.singleShot(1800, lambda: shell.main.resize(1122, 752))
    probe = Probe(shell, room)
    app.exec()
    return probe.result


# Keep the production bootstrap through config.bind_service, including the session token.
old_bind = config.bind_service


def bind(port):
    old_bind(port)
    from native_app import main

    main.main = drive


config.bind_service = bind
raise SystemExit(commercial.run())
