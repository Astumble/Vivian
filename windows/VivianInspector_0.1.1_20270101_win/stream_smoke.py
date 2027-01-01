"""隔离版动作网络实算 → 独立命名管道 → 离屏监测页。全程标记为 preview。"""
import math
import os
from pathlib import Path
from random import SystemRandom
import sys
from time import perf_counter

BASE = Path(__file__).resolve().parent
sys.dont_write_bytecode = True
sys.path.insert(0, str(BASE))
from smoke import isolated, require, run_page, versions


def check_stream(desktop, home: Path, root: Path) -> int:
    sys.path[:0] = [str(root / folder) for folder in ("app", "app/src", "harness/python/sdk/src")]
    from native_app.inspector_feed import Feed
    from native_app.live2d import learning
    from PySide6.QtCore import QTimer

    db, _, _ = versions(home)
    model = learning.Brain(Path(learning.__file__).parent / "seed")
    require(model.weights is not None, "isolated action model loaded")
    rng = SystemRandom()
    feeds = []
    errors = []

    def start(view):
        pipe = view.bridge.receiver.name
        if not pipe.startswith(desktop.PIPE + "-check-"):
            raise RuntimeError("unexpected receiver")
        for _ in range(2):
            feed = Feed(pipe, preview=True)
            feed.start()
            feeds.append(feed)
        send_when_ready()

    def send_when_ready():
        if not all(feed.online for feed in feeds):
            QTimer.singleShot(70, send_when_ready)
            return
        try:
            for feed in feeds:
                measure(feed)
        except Exception:
            errors.append(True)

    def measure(feed):
        scene = rng.randrange(len(learning.SCENES))
        features = [float(i == scene) for i in range(len(learning.SCENES))]
        features.extend([learning.VALENCE[scene], learning.ENERGY[scene]])
        features.extend(rng.random() for _ in range(6))
        before = perf_counter()
        output = model.predict(features)
        elapsed = (perf_counter() - before) * 1000
        if not output or not math.isclose(sum(output["scores"]), 1, abs_tol=1e-6):
            raise ValueError("prediction")
        feed.send("stage", "done", ms=elapsed, scores=output["scores"], controls=output["controls"])

    def cleanup():
        for feed in feeds:
            feed.close()
        for feed in feeds:
            feed.thread.join(2)
        require(not errors and not any(f.thread.is_alive() for f in feeds), "feed shutdown")

    steps = [
        ("empty monitor", "tab==='monitor' && data && !busy && Object.values(monitorUI.rows).every(a=>!a.length)",
         start),
        ("two preview connections", "monitorUI.rows.preview.length===2 && "
         "new Set(monitorUI.rows.preview.map(r=>r.run)).size===2 && "
         "new Set(monitorUI.rows.preview.map(r=>r.link)).size===2 && "
         "monitorUI.rows.preview.every(r=>r.channel==='stage' && r.phase==='done' && "
         f"r.pid==={os.getpid()} && r.values.ms>0 && r.values.scores.length===8 && "
         "Math.abs(r.values.scores.reduce((a,b)=>a+b,0)-1)<1e-6) && "
         "!monitorUI.rows.live.length && !monitorUI.rows.lab.length",
         "$('sourceKind').value='preview';$('sourceKind').dispatchEvent(new Event('change'))"),
        ("select preview", "$('sourceKind').value==='preview'", "$('freeze').click()"),
        ("pause", "$('freeze').getAttribute('aria-pressed')==='true'", lambda _: feeds[0].close()),
        ("disconnect purges paused data", "monitorUI.rows.preview.length===1 && "
         "$('freeze').getAttribute('aria-pressed')==='false'", "$('clearLive').click()"),
        ("clear preview", "Object.values(monitorUI.rows).every(a=>!a.length)", lambda _: measure(feeds[1])),
        ("new inference after clear", "monitorUI.rows.preview.length===1 && "
         "monitorUI.rows.preview[0].seq>2 && !monitorUI.rows.live.length", lambda _: feeds[1].close()),
        ("disconnect purges remaining data", "Object.values(monitorUI.rows).every(a=>!a.length) && "
         "!$('linkState').classList.contains('online')", None),
    ]
    return run_page(desktop, db, steps, cleanup=cleanup)


def main(base: Path = BASE) -> int:
    if sys.argv[1:]:
        return 2
    try:
        with isolated(base) as (desktop, home, root):
            return check_stream(desktop, home, root)
    except Exception as error:
        if sys.stdout:
            print("FAIL stream", type(error).__name__, flush=True)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
