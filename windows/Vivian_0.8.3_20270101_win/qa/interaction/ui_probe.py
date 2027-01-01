"""Use Vivian's actual authenticated desktop renderer in a disposable project."""

import json
import os
import shutil
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / p) for p in (".", "app", "app/src", "harness/python/sdk/src")]
extended = "--workbench" in sys.argv
if extended:
    sys.argv.remove("--workbench")
out = ROOT / "reports/interaction" / time.strftime(("lab-" if extended else "ui-") + "%Y%m%d-%H%M%S")
work = out / "workspace"
inbox = work / "VoiceInbox"
inbox.mkdir(parents=True)
shutil.copyfile(ROOT / "reports/gsv_training/samples/fixture-01.wav", inbox / "example.wav")
os.environ.update(
    VIVIAN_HOME=str(out / "data"),
    FUSION_WORKSPACE=str(work),
    VIVIAN_FLOW_WINDOW="1",
    VIVIAN_API_KEY="",
    VIVIAN_LEARN="0",
    VIVIAN_BASE_URL="http://127.0.0.1:1",
    QTWEBENGINE_CHROMIUM_FLAGS="--no-proxy-server --single-process --disable-background-timer-throttling --disable-renderer-backgrounding",
)
for name in (
    "VIVIAN_TARGET_PROJECT",
    "VIVIAN_SHARED_PROJECTS",
    "VIVIAN_LEARNING_PROJECTS",
    "M9_JS_AFTER_LOAD",
    "VIVIAN_LIVE2D_PREVIEW",
):
    os.environ.pop(name, None)
# ruff: noqa: E402 -- desktop imports read the isolated environment at import time.
from native_app import commercial, personal

personal.PROFILE = out / "profile.json"
from vivian_agent import config
from PySide6.QtCore import QTimer, Qt
from PySide6.QtWidgets import QApplication


def record(**row):
    with (out / "observations.jsonl").open("a", encoding="utf8") as f:
        print(json.dumps(dict(row, at=time.time()), ensure_ascii=False), file=f)
    print(row, flush=True)


def load_training_fixture():
    from vivian_agent.extensions.agents.vivian import project_id
    from native_app.interaction.library import Library, scope
    from native_app.interaction.studio import Studio
    from native_app.live2d.profile import within, save

    # Restore measured progress and sandbox-only synthetic clips, never an external voice.
    source = ROOT / "reports/interaction/training-20261229-015057/data/interaction"
    (origin,) = source.glob("*/profiles.json")
    target = out / "data/interaction" / project_id(work.resolve())
    target.mkdir(parents=True)
    state = json.loads(origin.read_text(encoding="utf8"))
    voice = state["profiles"]["demo"]
    voice["previous"] = voice["active"] = "base"
    voice["versions"] = {"base": voice["versions"]["base"]}
    save(target / "profiles.json", state)
    records = json.loads((origin.parent / "library.json").read_text(encoding="utf8"))
    save(target / "library.json", records)
    for name in ["clips/" + item + ".wav" for item in voice["clips"]] + [
        r["file"] for r in records.values()
    ]:
        dest = within(target, name)
        dest.parent.mkdir(exist_ok=True)
        shutil.copyfile(within(origin.parent, name), dest)
    approved = next(k for k, v in records.items() if json.loads(v["scope"])[2] == "base")
    # This explicitly synthetic demo is a UI fixture. Never migrate a real/legacy cache.
    # Bind only its verified Chinese base example in this disposable workspace.
    base = Studio(work, target).snapshot()
    assert base["ref"]["lang"] == "zh" and base["profile"] == "demo"
    assert records[approved]["text"] == "你好，今天我们一起检查声音。"
    records[approved]["scope"] = scope(base, records[approved]["style"])
    save(target / "library.json", records)
    Library(target).approve(approved, True)
    task = list(state["tasks"].values())[-1]
    record(source=str(source.relative_to(ROOT)), losses=task["losses"], approved=approved)


if extended:
    load_training_fixture()


def drive(room):
    from native_app.main import ShellController
    from native_app.pet_window import attach

    QApplication.setAttribute(Qt.ApplicationAttribute.AA_ShareOpenGLContexts)
    app = QApplication(sys.argv)
    app.setApplicationName("Vivian Interaction QA")
    attach(app, room)
    shell = ShellController(app)
    window = shell.main
    window.setAttribute(Qt.WA_ShowWithoutActivating)
    window.setWindowFlag(Qt.WindowStaysOnBottomHint)
    window.setWindowFlag(Qt.Tool)
    shell.start()
    window.resize(1150, 790)
    window.move(25, 25)
    page = window.page
    actions = [
        ('[data-view="interaction"]', "", "open"),
        ("#open-voice-console", "", "stage"),
        ("#ix-start", "", "launch"),
        ("#ix-doctor", "", "overview"),
        ("#ix-tab-6", "CPU 运行库", "diagnosis"),
        ("#ix-fit-net", "", "training"),
        ("#ix-rank", "留出测试", "network"),
        ("#ix-rank", "你好。", "ranked"),
        ("#ix-tab-7", "没有候选", "abstain"),
        ("#ix-decide", "", "preferences"),
        ("#ix-tab-1", "详细回应", "decision"),
        ("#ix-samples", "", "permissions"),
        ("#ix-preview", "练习窗口 1", "selected"),
        ("#ix-sample-plan", "原生控件", "preview"),
        ("#ix-grant", "", "granted"),
        ("#ix-execute", "已授权 2 个窗口", "steps"),
        ("#ix-deny-step", "只允许这一步", "approval"),
        ("#ix-revoke", "denied", "denial"),
        ("#ix-tab-3", "已授权 0 个窗口", "revoked"),
        ("#ix-inbox", "", "studio"),
        ("#ix-rights", "example.wav", "rights"),
        ("#ix-import", "", "ingest"),
        ('[id^="ix-clip-approve-"]', "待审核", "clips"),
        ('[id^="ix-clip-ref-"]', "已审核", "clipreview"),
        ("#ix-load-role", "当前参考", "role"),
        ("#ix-tab-6", "当前绑定 fish", "bound"),
        ("#ix-batch-start", "批量预制常用语", "preset"),
        ("#ix-batch-stop", "预制中", "batch"),
        ("#ix-batch-review", "已停止", "stopped-batch"),
        ("#ix-tab-4", "语音入库标准", "batchreview"),
        ("#ix-tab-5", "两段本地训练", "versions"),
        ("#ix-tab-2", "语音入库标准", "quality"),
        ("#ix-stop", "按住说话", "small"),
        ("#ix-power", "已请求全部停止", "stop"),
        ("#ix-close", "开始使用本机交互", "closed"),
    ]
    if extended:
        actions = (
            actions[:3]
            + [
                ("#ix-tab-4", "概览", "open-chart"),
                ("#ix-loss-gpt summary", "最近 3 个实测值", "chart-scroll"),
                ("#ix-tab-5", "3.611227", "chart"),
                ("#ix-find", "共 2 条", "find-none"),
                ("#ix-find", "没有符合条件", "find-approved"),
                ('[id^="ix-regenerate-"]', "共 1 条", "regenerate"),
                ("#ix-find", "已生成，请检查新候选", "find-pending"),
                ("#ix-tab-6", "共 2 条", "pending"),
                ("#ix-batch-start", "批量预制常用语", "preset"),
                ("#ix-batch-pause", "预制中", "request-pause"),
                ("#ix-batch-next", "预制已暂停", "promote"),
                ("#ix-batch-resume", "下一句 · 再见。", "reordered"),
                ("#ix-batch-stop", "预制中", "resumed"),
                ("#ix-tab-4", "已停止", "cancelled"),
                ("#ix-stop", "最近 3 个实测值", "small-chart"),
            ]
            + actions[-2:]
        )
    cursor = 0
    pending = False
    done = 1
    then = time.monotonic()
    timer = QTimer(shell)

    def finish(ok):
        nonlocal done
        timer.stop()
        done = 0 if ok else 1
        record(end=ok, clients=room.status()["clients"])
        window.close()
        QTimer.singleShot(1000, app.quit)

    def check():
        nonlocal pending, then
        if pending or not shell.page_initialized:
            if time.monotonic() - then > 60:
                finish(False)
            return
        if cursor == len(actions):
            finish(True)
            return
        selector, required, name = actions[cursor]
        pending = True
        expr = """(()=>{const q=s=>document.querySelector(s),root=q('#voice-console'),m=q('#voice-console main');
        const txt=root?.innerText||'',b=q(%s);
        return JSON.stringify({ok:!!b&&!b.disabled&&!!b.getClientRects().length&&txt.includes(%s),txt:txt.slice(-620),
          width:innerWidth,overflow:m?m.scrollWidth-m.clientWidth:0});})()""" % (
            json.dumps(selector),
            json.dumps(required),
        )
        page.runJavaScript(expr, lambda r: observed(selector, name, json.loads(r or "{}")))

    def observed(selector, name, r):
        nonlocal pending, cursor, then
        pending = False
        if not r.get("ok"):
            if time.monotonic() - then > (220 if extended else 22):
                record(failed=selector, state=r)
                window.view.grab().save(str(out / "failure.png"))
                finish(False)
            return
        if name in (
            "chart",
            "regenerate",
            "pending",
            "reordered",
            "resumed",
            "small-chart",
            "stage",
            "overview",
            "diagnosis",
            "ranked",
            "abstain",
            "decision",
            "preview",
            "approval",
            "denial",
            "clips",
            "versions",
            "quality",
            "small",
            "batch",
            "stopped-batch",
        ):
            window.view.grab().save(str(out / (name + ".png")))
        if name in ("small", "small-chart") and r["overflow"] > 1:
            record(failed="small-overflow", state=r)
            return finish(False)
        record(click=selector, step=name, overflow=r["overflow"], width=r["width"], tail=r["txt"][-165:])
        if extended:
            setup = {
                "chart-scroll": "document.querySelector('#ix-loss-gpt').scrollIntoView({block:'center'})",
                "find-none": "document.querySelector('#ix-search').value='不存在的句子'",
                "find-approved": "document.querySelector('#ix-search').value='检查声音';document.querySelector('#ix-filter').value='approved'",
                "regenerate": "document.querySelector('#ix-find').scrollIntoView({block:'center'})",
                "find-pending": "document.querySelector('#ix-filter').value='pending'",
                "promote": "document.querySelector('#ix-batch-pending').value='再见。'",
            }
            if name in setup:
                page.runJavaScript(setup[name])
            if name == "cancelled":
                window.resize(740, 560)
                page.setZoomFactor(1.25)
        if name == "ranked":
            page.runJavaScript("""document.querySelector('#ix-query').value='不用暂停';""")
        if name == "clips":
            page.runJavaScript(
                """document.querySelector('#voice-console main textarea').value='你好，这是一段离线测试语音。今天我们一起检查声音和画面。';"""
            )
        if name == "preset":
            page.runJavaScript(
                """document.querySelector('#ix-batch-start').scrollIntoView({block:'center'});"""
            )
        if name == "granted":
            page.runJavaScript("""document.querySelectorAll('#voice-console main section:first-child .ix-stack input').forEach(n=>n.checked=true);
                document.getElementById('ix-level').value='2';""")
        page.runJavaScript("document.querySelector(" + json.dumps(selector) + ").click()")
        if name == "quality":
            window.resize(740, 560)
            page.setZoomFactor(1.25)
        cursor += 1
        then = time.monotonic()

    timer.timeout.connect(check)
    timer.start(850)
    app.exec()
    return done


bind_original = config.bind_service


def bind(port):
    bind_original(port)
    from native_app import main

    main.main = drive


config.bind_service = bind
print(out, flush=True)
raise SystemExit(commercial.run())
