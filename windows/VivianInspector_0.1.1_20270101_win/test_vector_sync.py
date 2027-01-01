"""Test real CPU BGE and the offscreen page. --discover uses V1, --check uses an explicit pipe."""
import json
import math
import os
from pathlib import Path
import sys
import tempfile
import time
import unittest
from uuid import uuid4

HERE = Path(__file__).resolve().parent


class Protocol(unittest.TestCase):
    def test_reject_malformed_and_private_fields(self):
        from vector_packet import sanitize_vector
        blank = dict(epoch=1, active=1, chats=[[1, 1]], nodes=[[2, 1, 0, 0, 0]], state=0, point=[], opid=0)
        frame = dict(channel="vector", phase="snapshot", pid=17, run="0123456789ab",
                     time=time.time(), seq=1, preview=False, values=blank)
        self.assertIsNotNone(sanitize_vector(frame, 17))
        self.assertIsNone(sanitize_vector(frame, 18))
        for bad in (dict(preview=True), dict(time=0), dict(seq=True), dict(group="a"*12), dict(run="bad")):
            self.assertIsNone(sanitize_vector(dict(frame, **bad), 17))
        for bad in (dict(prompt="denied"), dict(active=2), dict(chats=[[1, 1]] * 2), dict(ms=math.nan),
                    dict(nodes=[[2, 2, 0, 0, 0]]), dict(nodes=[[2, 1, 2, 0, 0]]),
                    dict(nodes=[[2, 1, 0, 0, 0, 0, 0, math.inf]]), dict(nodes=[[2, 1, 0, 0, 0] + [0]*512]),
                    dict(state=4), dict(point=[0]*512), dict(state=4, point=[1, 1, 1]),
                    dict(chats=[[1, 1], [2, 1]], nodes=[[2, 1, 0, 0, 0], [3, 2, 2, 0, 0]])):
            self.assertIsNone(sanitize_vector(dict(frame, values=dict(blank, **bad)), 17))


def _client(root, pipe, base):
    # This process is only started by check(), with a newly created test directory.
    assert pipe.startswith(("Vivian-0111-02-", "discover-")) and len(pipe.split("-")[-1]) == 32
    discovery = pipe.startswith("discover-")
    if discovery:
        assert os.environ.get("VIVIAN_INSPECTOR_TEST") == pipe.split("-")[-1]
    assert base.is_relative_to(root / ".scratch") and base.name.startswith("client-")
    area, home = base / "project", base / "home"
    area.mkdir(exist_ok=True)
    os.environ.update(VIVIAN_HOME=str(home), FUSION_WORKSPACE=str(area), VIVIAN_LEARN="0",
                      VIVIAN_SHARED_PROJECTS="", VIVIAN_LEARNING_PROJECTS="")
    sys.path[:0] = [str(root / name) for name in (".", "app/src", "app", "harness/python/sdk/src")]
    from native_app import inspector_feed
    from native_app.interaction.attention import Drafts
    from native_app.live2d.room import DraftIntent
    from native_app.local_memory import MemoryPanel
    from vivian_agent.application.memory_v7 import semantic
    from vivian_agent.bootstrap.workspace import close_workbench
    from vivian_agent.extensions.agents.vivian import memory_for
    from vivian_agent.workbench.api import WorkbenchService
    assert inspector_feed.ROOT == root and Path(semantic.__file__).resolve().is_relative_to(root / "app")
    inspector_feed.install(None if discovery else pipe)
    model = semantic.LocalBGE(root / "models/bge-small-zh-v1.5")
    wb = WorkbenchService(area, memory_registry=semantic.semantic_registry(model))
    panel = MemoryPanel(wb)
    drafts = Drafts(lambda tag: None, model=DraftIntent())
    notes = [n["id"] for n in wb.notes.list_notes() if n["kind"] == "chat"]
    query = "合成试验架标记用什么颜色？"
    try:
        if notes:
            panel.request(dict(action="focus", note=notes[0]))
        print("ready", flush=True)
        for raw in sys.stdin:
            command = raw.strip()
            if command == "exit":
                break
            if command == "create":
                result = wb.create_note(dict(kind="chat", title="合成会话" + str(len(notes))))
                assert result["ok"]
                notes.append(result["note"]["meta"]["id"])
            elif command.startswith("focus"):
                selected = None if command == "focus-" else notes[int(command[-1])]
                panel.request(dict(action="focus", note=selected))
            elif command == "query":
                reply = panel.request(dict(action="search", query=query))
                assert reply["ok"]
            elif command == "draft":
                drafts.change("typing")
                drafts.change("text", "合成向量输入检测，架子的标志是什么？")
            elif command == "clear":
                drafts.change("clear")
            elif command == "pending":
                from vivian_agent.application.memory import Memory
                memory = memory_for(home, area, registry=wb.memory_registry)
                assert Memory.record(memory, "turnA", query, "合成试验架标记使用湖蓝色。", note=notes[0])
            elif command == "record":
                memory.index_turn("turnA")
                assert memory.record("turnB", "试验架在哪里？", "试验架在合成展区。", note=notes[0], previous="turnA")
                assert memory.record("turnC", "展区标记是什么颜色？", "使用绿色标记。", note=notes[1])
                assert memory.record("turnPrivate", "仅限本地", "隐藏", note=notes[0])
                assert memory.index_error is None
            elif command == "learn":
                memory.learn("turnB", dict(summary="合成展区的试验架", concepts=["架子"], importance=.6, links=[]))
            elif command == "undo":
                memory.undo("turnB")
            elif command == "motion":
                from native_app.live2d.generator import fit, operations
                result = fit(uuid4().int % 100_000, opid=next(operations))
                assert result["info"]["steps"] == 600
            elif command == "affect":
                from native_app.interaction.affect import observe_text
                assert observe_text("合成现场观测已经完成。")
            elif command == "fallback":
                memory.search(query, sparse_only=True)
            elif command == "remove":
                assert wb.delete_note(notes[1])["ok"]
            else:
                raise AssertionError("unknown local test step")
            print("done", flush=True)
    finally:
        drafts.close()
        inspector_feed._feed.close()
        close_workbench(wb)


def check(root, motion=False, discovery=False):
    # Never attach to an existing workstation or display server.
    assert root.name == "Vivian_0.8.3_20270101_win" and (root / "app/native_app/inspector_vectors.py").is_file()
    assert Path(sys.executable).resolve().is_relative_to(root / ".venv")
    scratch = root / ".scratch"
    assert scratch.is_dir()
    os.environ.update(QT_QPA_PLATFORM="offscreen", HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1",
                      QTWEBENGINE_CHROMIUM_FLAGS="--disable-gpu --disable-background-networking --disable-component-update")
    token = uuid4().hex
    os.environ["VIVIAN_INSPECTOR_TEST"] = token
    sys.path.insert(0, str(HERE))
    from PySide6.QtCore import QProcess
    from PySide6.QtWidgets import QApplication
    from PySide6.QtWebEngineCore import QWebEnginePage, QWebEngineProfile
    from PySide6.QtWebEngineWidgets import QWebEngineView
    from field_view import Relay, open_field
    from stream import Receiver
    from shiboken6 import delete
    app = QApplication([])
    assert app.platformName() == "offscreen"
    pipe = ("discover-" if discovery else "Vivian-0111-02-") + token
    receiver = Receiver(None if discovery else pipe)
    if discovery:
        assert receiver.name.endswith(token)
    host = QWebEngineView()
    profile = QWebEngineProfile(app)
    assert profile.isOffTheRecord()
    host.setPage(QWebEnginePage(profile, host))
    relay = Relay(host)
    receiver.batch.connect(relay.accept)
    view = open_field(host, relay)
    view.resize(1200, 780)
    # The page has no visible host window, profile storage, screenshot or recording.
    view.page().setVisible(True)
    assert not host.isVisible() and not view.isVisible()
    receiver.start()
    assert not receiver.error
    workers = []
    maximum = 0
    private_field = False

    def inspect(raw):
        nonlocal maximum, private_field
        for row in json.loads(raw)["rows"]:
            if row["channel"] != "vector":
                continue
            s = json.dumps(row, ensure_ascii=False, separators=(",", ":"))
            private_field |= any(m in s for m in ("turnA", "turnB", "turnC", "turnPrivate", "合成", "试验架", "project"))
            maximum = max(maximum, len(s.encode()))
    receiver.batch.connect(inspect)

    def wait(predicate, why, timeout=12):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            app.processEvents()
            if view.errors:
                raise AssertionError(("offscreen JS error line", view.errors[-1][0], view.errors[-1][1][:100]))
            if predicate():
                return
            time.sleep(.01)
        raise AssertionError(why)

    def js(expression):
        result = []
        view.page().runJavaScript(expression, result.append)
        wait(lambda: result, "JS wait", 5)
        return result[0]

    def expect(expr, label):
        wait(lambda: js("Boolean(" + expr + ")"), label)
        print("PASS", label, flush=True)

    def ack(child, expected):
        wait(lambda: child.canReadLine() or child.state() == QProcess.ProcessState.NotRunning, expected, 30)
        if child.state() == QProcess.ProcessState.NotRunning:
            # Report only exception types, never request content.
            errors = bytes(child.readAllStandardError()).decode("utf-8", "ignore").splitlines()
            raise RuntimeError("client failed: " + (errors[-1].split(":")[0] if errors else "no output"))
        assert bytes(child.readLine()).strip().decode() == expected

    def start(base):
        proc = QProcess()
        proc.setWorkingDirectory(str(root))
        proc.start(sys.executable, ["-I", "-B", "-X", "utf8", str(Path(__file__).resolve()),
                                    "--client", str(root), pipe, str(base)])
        workers.append(proc)
        ack(proc, "ready")
        return proc

    def step(child, command):
        child.write((command + "\n").encode())
        if command == "exit":
            wait(lambda: child.state() == QProcess.ProcessState.NotRunning, "exit", 12)
            assert child.exitCode() == 0
        else:
            ack(child, "done")

    def shutdown():
        for child in workers:
            if child.state() != QProcess.ProcessState.NotRunning:
                child.write(b"exit\n")
                child.waitForFinished(8000)
        receiver.close()
        delete(host)
        delete(profile)

    with tempfile.TemporaryDirectory(prefix="client-", dir=scratch) as primary, \
            tempfile.TemporaryDirectory(prefix="client-", dir=scratch) as other:
        try:
            wait(lambda: relay.listening, "webchannel")
            js("$('toVector').click()")
            a = start(primary)
            if motion:
                js("$('toTrain').click();$('curves').click()")
                for iteration in (1, 2):
                    step(a, "motion")
                    wait(lambda: len([r for r in relay.rows if r["channel"] == "motion" and
                                      r["phase"] == "train"]) == 11 * iteration, "motion pipe")
                    events = [r["values"] for r in relay.rows if r["channel"] == "motion" and
                              r["phase"] == "train"][-11:]
                    assert [r["steps"] for r in events] == [1, *range(60, 601, 60)]
                    assert len({r["opid"] for r in events}) == 1
                    expect("$('curves').textContent.includes('连续动作回归')&&"
                           "$('metricScope').textContent.includes('第 600 步')&&"
                           "$('metricScope').textContent.includes('11 次采样')", "real regression steps")
                    sample = events[-1]
                    expect(f"$('lossValue').textContent===({sample['loss']}).toFixed(4)+' / —'&&"
                           f"$('gradValue').textContent===({sample['grad']}).toFixed(4)+' / —'&&"
                           "$('deltaValue').textContent==='—'&&$('layerBars').textContent.includes('未采集')",
                           "exact live loss and gradient, missing metrics blank")
                    expect("""(() => {
                      if(!$('metricScope').getClientRects().length||$('statsPage').hidden)return false;
                      function painted(id,r,g,b){
                        const c=$(id);
                        if(!c.getClientRects().length||!c.width||!c.height)return false;
                        const d=c.getContext('2d').getImageData(0,0,c.width,c.height).data;
                        let count=0;
                        for(let i=0;i<d.length;i+=4)
                          if(Math.abs(d[i]-r)+Math.abs(d[i+1]-g)+Math.abs(d[i+2]-b)<10&&++count>24)return true;
                        return false
                      }
                      return painted('lossChart',8,121,112)&&painted('gradChart',173,87,18)
                    })()""", "regression curves painted")
                step(a, "affect")
                wait(lambda: any(r["channel"] == "affect" and r["phase"] == "update"
                                 for r in relay.rows), "affect pipe")
                expect("$('curves').textContent.includes('连续动作回归')&&"
                       "$('metricScope').textContent.includes('11 次采样')", "affect excluded")
                step(a, "exit")
                expect("$('curves').textContent==='训练曲线'&&$('lossValue').textContent==='— / —'",
                       "motion clear on disconnect")
                return
            expect("scene.frame?.space&&scene.frame.chats.length===0&&!scene.nodes.length", "empty project")
            step(a, "create")
            expect("scene.frame?.chats?.length===1&&!scene.nodes.length&&!scene.frame.target.raw&&"
                   "$('list').innerText.includes('暂无可见轮次')", "new chat no invented point")
            step(a, "focus0")
            expect("scene.frame?.active>0&&scene.frame.chats[0].active", "active chat")
            first = js("scene.frame.active")
            step(a, "query")
            expect("scene.frame?.kind==='还没有向量索引'&&!scene.frame.target.raw", "no-index fallback")
            step(a, "draft")
            expect("scene.frame?.targetName==='输入'&&scene.frame.target.raw?.length===3&&"
                   "!scene.nodes.length&&$('loader').hidden", "real draft CPU BGE")
            step(a, "clear")
            expect("scene.frame?.space&&!scene.frame.target.raw", "input cleared")
            step(a, "create")
            step(a, "focus1")
            expect(f"scene.frame?.active&&scene.frame.active!=={first}&&scene.frame.chats.length===2", "second chat")
            step(a, "pending")
            expect("scene.frame?.visible===1&&!scene.nodes.length&&!scene.frame.target.raw&&"
                   "$('list').querySelector('.result .score')?.textContent==='待编码'", "pending turn without point")
            js("$('list').querySelector('.result').click()")
            expect("!$('coords').children.length&&$('answer').textContent.includes('暂无当前版本编码')",
                   "pending detail has no coordinates")
            step(a, "record")
            expect("scene.frame?.space&&scene.nodes.length===3&&scene.frame.kind!=='还没有向量索引'&&scene.frame.total===3&&"
                   "scene.frame.chats[0].total===1&&scene.frame.chats[1].total===2&&"
                   "scene.nodes.some(n=>n.previous)&&!scene.frame.target.raw", "index ownership and privacy")
            expect("scene.drawn.length===3&&historyFrames.length===0", "three rendered points, no replay")
            step(a, "focus0")
            expect(f"scene.frame?.active==={first}&&scene.nodes.filter(n=>n.current).length===2", "return to indexed chat")
            step(a, "query")
            expect("scene.frame?.space&&scene.frame.targetName==='查询'&&scene.frame.target.raw?.length===3"
                   "&&scene.frame.hits.length>0&&scene.nodes.some(n=>n.rank===1)", "real ranked query")
            js("$('vectorFilter').value='search';$('vectorFilter').onchange()")
            expect("scene.frame?.kind==='检索'&&scene.frame.hits.length>0", "personal event filter")
            js("$('vectorFilter').value='space';$('vectorFilter').onchange()")
            expect("scene.frame?.space&&scene.nodes.length===3&&!historyFrames.length", "current state filter")
            step(a, "fallback")
            expect("scene.frame?.kind.includes('备用')&&!scene.frame.target.raw&&!scene.frame.hits.length"
                   "&&scene.nodes.length===3", "sparse fallback clears query")
            step(a, "learn")
            expect("scene.nodes.some(n=>n.previous&&n.revision===1)", "new revision indexed")
            step(a, "undo")
            expect("scene.nodes.some(n=>n.previous&&n.revision===2)", "undo reindexes current version")
            step(a, "focus-")
            expect("scene.frame?.active===0&&!scene.frame.target.raw&&scene.nodes.length===3", "selection clear")
            step(a, "focus0")
            step(a, "remove")
            expect("scene.frame?.chats?.length===1&&scene.nodes.length===2", "removed chat evicted")
            before = js("$('fieldProcess').value")
            receiver.close()
            relay.clear()
            expect("!scene.frame&&!scene.nodes.length&&!historyFrames.length", "disconnect clear")
            # Reconnect the same running workbook without another search or input.
            until = time.monotonic() + 1.7
            wait(lambda: time.monotonic() >= until, "wait for local disconnect")
            receiver.start()
            expect("scene.frame?.space&&scene.nodes.length===2&&!scene.frame.target.raw", "same PID reconnect")
            assert js("$('fieldProcess').value") != before
            b = start(other)
            expect("$('fieldProcess').options.length===2", "new second process")
            js("$('fieldProcess').selectedIndex=1;$('fieldProcess').onchange()")
            expect("scene.frame?.space&&!scene.nodes.length&&!scene.frame.chats.length&&!historyFrames.length",
                   "source switch clears old coordinates")
            step(b, "exit")
            expect("scene.frame?.space&&scene.nodes.length===2", "source removal restores remaining process")
            step(a, "exit")
            expect("!scene.frame&&!scene.nodes.length&&!$('fieldProcess').value", "all sources disconnected")
            c = start(primary)
            expect("scene.frame?.active&&scene.nodes.length===2&&scene.frame.chats.length===1&&"
                   "!scene.frame.target.raw&&!historyFrames.length", "fresh process rehydrates actual SQLite index")
            step(c, "exit")
            assert 0 < maximum < 16384 and not private_field and not view.errors
            print("PASS max sanitized bytes", maximum, flush=True)
        finally:
            shutdown()


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] in ("--check", "--motion", "--discover"):
        check(Path(sys.argv[2]).resolve(), motion=sys.argv[1] == "--motion", discovery=sys.argv[1] == "--discover")
    elif len(sys.argv) == 5 and sys.argv[1] == "--client":
        _client(Path(sys.argv[2]).resolve(), sys.argv[3], Path(sys.argv[4]).resolve())
    else:
        sys.path.insert(0, str(HERE))
        unittest.main()
