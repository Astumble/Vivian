"""复制最少量程序到隔离目录，验证跨目录主动探测和协议握手，不连接日用窗口。"""
import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import time
import unittest
from uuid import uuid4

HERE = Path(__file__).resolve().parent


def make_mirror(base: Path) -> tuple[Path, Path, Path]:
    from runtime import ROOT
    work = base / "VivianAgent" / ROOT.name
    test = base / "VivianLab/current_test_version/Vivian_9.3.2_20300102_win"
    inspector = base / "VivianLab/Test_Tools" / HERE.name
    inspector.mkdir(parents=True)
    for module in ("desktop.py", "stream.py", "runtime.py"):
        shutil.copyfile(HERE / module, inspector / module)
    relative = Path("app/native_app/inspector_feed.py")
    candidate = ROOT
    for path, source in ((work, ROOT), (test, candidate)):
        (path / relative).parent.mkdir(parents=True)
        shutil.copyfile(source / relative, path / relative)
    return work, test, inspector


def load_feed(root: Path):
    file = root / "app/native_app/inspector_feed.py"
    spec = importlib.util.spec_from_file_location("local_feed", file)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert module.ROOT == root and root.is_relative_to(HERE / ".scratch")
    return module.Feed()


def verify(base: Path) -> None:
    os.environ["VIVIAN_INSPECTOR_TEST"] = uuid4().hex
    from PySide6.QtCore import QCoreApplication
    assert base.resolve().parent == HERE / ".scratch"
    sys.path.insert(0, str(HERE))
    work, test, inspector = make_mirror(base)
    # 重新加载镜像中的部署模块，避免与已运行的测试台或日常工程相连。
    del sys.modules['runtime']
    sys.path.insert(0, str(inspector))
    import desktop
    import stream
    assert desktop.BASE == inspector and desktop.ROOT == work and desktop.COMPARE_DB.is_relative_to(base)
    assert Path(stream.__file__).resolve().parent == inspector
    app = QCoreApplication([])
    bridge = desktop.Bridge(None, desktop.COMPARE_DB)
    private = desktop.Bridge(None, base / "private.sqlite")
    feeds = [load_feed(test), load_feed(work)]
    test_feed, work_feed = feeds

    batches = []
    checks = []
    bridge.pulse.connect(lambda s: batches.append(json.loads(s)))

    def spin(seconds: float) -> None:
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            app.processEvents()
            time.sleep(.005)

    def wait_for(condition, label: str) -> None:
        end = time.monotonic() + 4
        while not condition() and time.monotonic() < end:
            spin(.01)
        assert condition(), label
        checks.append(label)

    def members():
        return {c['run'] for c in batches[-1]['clients']} if batches else set()

    def values():
        return [(r['run'], r['values']) for batch in batches for r in batch['rows']]

    try:
        # 先开被测版，后开监测器。单独测试库的监听必须与现场隔离。
        test_feed.start()
        private.command('{"action":"connect"}')
        spin(.65)
        assert not test_feed.online and not private.receiver.clients
        assert not test_feed.send("agent", "start", input=9)
        bridge.command('{"action":"connect"}')
        wait_for(lambda: members() == {test_feed.run} and test_feed.online,
                 'renamed Agent was not discovered')
        client = batches[-1]["clients"][0]
        assert client["protocol"] == 1 and client["version"] == "9.3.2"
        assert "metrics" in client["capabilities"]
        for _ in range(3):
            bridge.command('{"action":"connect"}')
        spin(.2)
        assert len(bridge.receiver.clients) == 1 and batches[-1]["clients"] == [client]
        assert test_feed.send("agent", "start", input=7, prompt="PRIVATE-FIXTURE")
        wait_for(lambda: values() == [(test_feed.run, {"input": 7})], 'test input not shown or leaked')
        # 监测器先开，再开工作版。两个根共用一个完整在线列表，不能互相覆盖。
        work_feed.start()
        wait_for(lambda: members() == {f.run for f in feeds}, 'paired roots not simultaneously online')
        assert len({c['link'] for c in batches[-1]['clients']}) == 2
        assert {c['run']: c['edition'] for c in batches[-1]['clients']} == {
            work_feed.run: "work", test_feed.run: "test"}
        assert work_feed.send("agent", "start", input=3)
        assert test_feed.send("agent", "start", input=5)
        wait_for(lambda: len(values()) == 3, 'missing parallel events')
        assert {(run, v["input"]) for run, v in values()} == {
            (work_feed.run, 3), (test_feed.run, 7), (test_feed.run, 5)}
        work_feed.close()
        wait_for(lambda: members() == {test_feed.run}, 'work close disconnected test')
        assert test_feed.send("agent", "start", input=8)
        wait_for(lambda: values()[-1] == (test_feed.run, {"input": 8}), 'test no longer routed')
        bridge.receiver.close()
        wait_for(lambda: not test_feed.online, 'receiver did not release streams')
        batches.clear()
        bridge.command('{"action":"connect"}')
        wait_for(lambda: members() == {test_feed.run}, 'test did not reconnect')
        assert test_feed.send("agent", "start", input=15)
        wait_for(lambda: values() == [(test_feed.run, {"input": 15})], 'stale event on reconnect')
        test_feed.close()
        wait_for(lambda: not members() and not bridge.receiver.clients, 'disconnected source retained')
        assert not private.receiver.clients
        assert not any('PRIVATE-FIXTURE' in json.dumps(batch) for batch in batches)
        print('paired roots OK',len(checks),flush=True)
    finally:
        for feed in feeds:
            if feed.thread.ident is not None:
                feed.close()
        bridge.close()
        private.close()
        app.processEvents()


@unittest.skipUnless(os.name == 'nt', 'Windows named pipes')
class PairedRootsTests(unittest.TestCase):
    def test_production_roots_and_isolated_checks(self):
        scratch = HERE / ".scratch"
        scratch.mkdir(exist_ok=True)
        with TemporaryDirectory(prefix="paired-roots-", dir=scratch) as root:
            proc = subprocess.run([sys.executable, "-I", "-B", "-X", "utf8", str(Path(__file__).resolve()), "--verify", root],
                                  cwd=root, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                  timeout=40, encoding='utf8', errors='replace')
            self.assertEqual(proc.returncode, 0, proc.stdout)
            self.assertIn('paired roots OK',proc.stdout)


if __name__ == "__main__":
    if len(sys.argv)==3 and sys.argv[1]=="--verify":
        verify(Path(sys.argv[2]))
    else:
        unittest.main()
