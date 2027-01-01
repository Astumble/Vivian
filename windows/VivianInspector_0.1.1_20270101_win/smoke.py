"""离屏自检。只用合成版本、隔离版模型与临时比较库，不接入正在运行的工作台。"""
from contextlib import contextmanager
import os
from pathlib import Path
import sys
import tempfile
from uuid import uuid4
import zipfile

BASE = Path(__file__).resolve().parent
VERSION = "Vivian_0.8.3_20270101_win"


def require(ok: bool, label: str) -> None:
    if not ok:
        raise AssertionError(label)
    if sys.stdout:
        print("PASS", label, flush=True)


@contextmanager
def isolated(base: Path):
    """Set the environment before importing Qt, runtime, desktop or model code."""
    sys.dont_write_bytecode = True
    root = base.parent / VERSION
    python = root / ".venv/Scripts/python.exe"
    if not python.is_file() or not (root / "app/native_app").is_dir():
        raise FileNotFoundError("isolated version")
    sys.path.insert(0, str(base))
    import runtime

    with tempfile.TemporaryDirectory(prefix="VivianInspector-check-") as directory:
        home = Path(directory).resolve()
        previous = Path.cwd()
        env = runtime.environment(home)
        env.update(VIVIAN_INSPECTOR_TEST=uuid4().hex, QT_QPA_PLATFORM="offscreen", QT_QUICK_BACKEND="software",
                   QTWEBENGINE_CHROMIUM_FLAGS="--disable-gpu --no-proxy-server --disable-background-networking --log-level=3",
                   QT_LOGGING_RULES="*.debug=false;qt.webenginecontext.info=false",
                   XDG_CACHE_HOME=str(home), XDG_CONFIG_HOME=str(home), TMPDIR=str(home))
        os.environ.clear()
        os.environ.update(env)
        tempfile.tempdir = str(home)
        os.chdir(home)
        try:
            runtime.ROOT, runtime.PYTHON = root, python
            runtime.GSV, runtime.TRAIN = home / "disabled", home / "disabled.exe"
            import desktop
            desktop.PIPE = "VivianQA-" + uuid4().hex
            desktop.Page.javaScriptConsoleMessage = lambda *_: None
            yield desktop, home, root
        finally:
            os.chdir(previous)
    require(not home.exists(), "temporary workspace removed")


def versions(home: Path) -> tuple[Path, Path, Path]:
    from inspector import Library

    db = home / "pair.sqlite"
    project = home / "synthetic"
    file = project / "app/main.py"
    file.parent.mkdir(parents=True)
    book = Library(db, adjacent=True)
    for n in (1, 2):
        file.write_text(f"value = {n}\n", "utf8", newline="\n")
        book.capture(project)
    archive = home / "version.zip"
    with zipfile.ZipFile(archive, "w") as package:
        package.writestr("version/app/main.py", "value = 3\n")
    return db, project, archive


def run_page(desktop, db: Path, steps: list, *, setup=None, cleanup=None) -> int:
    """Run conditions in the real page. Never print JS, page contents or event payloads."""
    from PySide6.QtCore import QTimer
    from PySide6.QtWebEngineCore import QWebEngineProfile

    failed = True

    def check(app, view):
        page = view.page()
        profile = page.profile()
        require(app.platformName() == "offscreen" and profile.isOffTheRecord()
                and profile.httpCacheType() == QWebEngineProfile.HttpCacheType.NoCache
                and profile.persistentCookiesPolicy() ==
                QWebEngineProfile.PersistentCookiesPolicy.NoPersistentCookies, "private Qt profile")
        if setup:
            setup(view)
        timer = QTimer(view)
        timer.setSingleShot(True)

        def stop():
            if steps and sys.stdout:
                print("FAIL", steps[0][0], flush=True)
            app.exit(1)

        def poll():
            if steps:
                page.runJavaScript("(()=>{try{return !!(" + steps[0][1] +
                                   ")}catch{return false}})()", advance)

        def advance(ok):
            nonlocal failed
            if ok is not True:
                QTimer.singleShot(90, poll)
                return
            label, _, action = steps[0]
            try:
                if callable(action):
                    action(view)
                elif action:
                    page.runJavaScript(action)
            except Exception:
                stop()
                return
            require(True, label)
            steps.pop(0)
            if not steps:
                timer.stop()
                failed = False
                app.exit(0)
                return
            timer.start(15000)
            QTimer.singleShot(150, poll)

        timer.timeout.connect(stop)
        timer.start(22000)
        QTimer.singleShot(200, poll)

    try:
        result = desktop.main(db, check)
        return result or int(failed)
    finally:
        if cleanup:
            cleanup()


def check_versions(desktop, home: Path) -> int:
    from PySide6.QtWidgets import QFileDialog
    from inspector import Library

    db, project, archive = versions(home)
    QFileDialog.getExistingDirectory = lambda *_: str(project)
    QFileDialog.getOpenFileName = lambda *_: (str(archive), "")
    steps = [
        ("fresh monitor", "tab==='monitor' && data && !busy && !Object.keys(results).length && "
         "Object.values(monitorUI.rows).every(a=>!a.length) && !sync.models", "go('models')"),
        ("blank single-test inputs", "tab==='models' && sync.models && !run && !M01.current && !Object.keys(results).length && "
         "Object.keys(values).length===10 && Object.values(values).every(v=>!v) && !$('value').value && "
         "!$('out').querySelector('canvas') && !$('all').disabled", "$('all').click()"),
        ("batch requires explicit input", "$('svBatch')?.open && "
         "$('svBatch').querySelectorAll('[data-sv-key]').length===10 && "
         "[...$('svBatch').querySelectorAll('[data-sv-key]')].every(n=>!n.value)",
         "$('svBatch').querySelector('.primary').click()"),
        ("empty batch blocked", "$('svBatch')?.open && $('svBatch').querySelector('[role=status]').textContent && "
         "!busy && !run && !Object.keys(results).length", "$('svBatch').close();go('summary')"),
        ("adjacent pair", "tab==='summary' && data.history.length===2 && data.rows.length===1 && "
         "data.rows[0].path==='app/main.py' && !busy", "document.querySelector('[data-group=产品]').click()"),
        ("product filter", "tab==='files' && document.querySelector('#rows button')",
         "document.querySelector('#rows button').click()"),
        ("line diff", "$('code').textContent.includes('-value = 1') && $('code').textContent.includes('+value = 2')",
         "$('detail').close();$('folder').click()"),
        ("folder import", "data.end===3 && data.start===2 && !busy && !data.rows.length && sync.models",
         "$('sync').click()"),
        ("unchanged rescan", "data.end===4 && data.start===3 && !busy && !data.rows.length && sync.models",
         lambda _: (project / "app/main.py").write_text("value = 3\n", "utf8", newline="\n")),
        ("drift", "sync.drift?.includes('app/main.py') && !busy", "$('sync').click()"),
        ("changed rescan", "data.end===5 && data.start===4 && data.rows.length===1 && "
         "data.rows[0].status==='修改' && !busy && sync.drift?.length===0", "$('zip').click()"),
        ("archive read only", "data.end===6 && data.start===5 && data.history.length===2 && "
         "!data.rows.length && !busy && sync.error", None),
    ]
    result = run_page(desktop, db, steps)
    if not result:
        require([item["id"] for item in Library(db, adjacent=True).history()] == [6, 5],
                "reopen retains only the pair")
    return result


def check_model(root: Path) -> None:
    """Two fresh BGE runs with changing synthetic input. Keep no frames or source text."""
    import runtime
    previous = None
    for _ in range(2):
        count = 0
        identity = None

        def inspect(event):
            nonlocal identity, count
            if frame := event.get("scope"):
                pair = frame["uid"], frame["pid"]
                if identity not in (None, pair) or frame["seq"] != count + 1 or len(frame["panels"]) != 4:
                    raise AssertionError("scope")
                identity = pair
                count += 1

        text = "\n".join(uuid4().hex[:10] for _ in range(3))
        output = runtime.run_model(root, "bge", text, inspect)
        require(identity == (output["uid"], output["pid"]) and output["uid"] != previous
                and output["pid"] != os.getpid() and count == output["samples"] == 4
                and output["ms"] > 0 and len(output["bars"]) == 2, "fresh BGE CPU and four layer samples")
        previous = output["uid"]


def main(base: Path = BASE) -> int:
    if sys.argv[1:]:
        return 2
    try:
        with isolated(base) as (desktop, home, root):
            check_model(root)
            return check_versions(desktop, home)
    except Exception as error:
        if sys.stdout:
            print("FAIL smoke", type(error).__name__, flush=True)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
