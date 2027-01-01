"""离线 Qt 启动器。实验数据只驻留在本次窗口内存，不从桌面读取设置。"""
import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent
WORK = HERE.parents[2]


def isolate(root, smoke, hardware=False):
    for key in list(os.environ):
        if key.startswith(("FUSION_", "VIVIAN_", "M9_", "DEEPSEEK_", "QTWEBENGINE_")):
            del os.environ[key]
    os.environ.update(VIVIAN_HOME=str(root / "data"), VIVIAN_LEARN="0",
                      FUSION_WORKSPACE=str(root / "project"), APPDATA=str(root),
                      LOCALAPPDATA=str(root), TEMP=str(root), TMP=str(root),
                      QTWEBENGINE_CHROMIUM_FLAGS="--no-proxy-server --disable-frame-rate-limit" + (
                          " --disable-gpu --disable-background-networking --disable-extensions" if smoke and not hardware else
                          " --enable-gpu-rasterization --enable-zero-copy"))
    if smoke and not hardware:
        os.environ["QT_QPA_PLATFORM"] = "offscreen"
    sys.path[:0] = [str(WORK / x) for x in (".", "app/src", "app", "harness/python/sdk/src")]


def start(root: Path | None, smoke: bool, bench: bool = False, train_smoke: bool = False, *,
          parent: object | None = None, memory_only: bool = True, show_specialists: bool = False,
          live_vectors=None) -> object:
    if not memory_only:
        raise ValueError("M01 仅支持内存实验。")
    from PySide6.QtCore import QObject, QUrl, Signal, Slot, Qt
    from PySide6.QtWidgets import QApplication
    from PySide6.QtWebChannel import QWebChannel
    from PySide6.QtWebEngineCore import QWebEngineSettings, QWebEnginePage, QWebEngineProfile
    from PySide6.QtWebEngineWidgets import QWebEngineView
    from qa.M01.vector_lab.lab import Lab
    from vivian_agent.application.memory_v7 import semantic

    if not Path(semantic.__file__).resolve().is_relative_to(WORK / "app"):
        raise RuntimeError("未加载开发副本")
    app = QApplication.instance() if parent is not None else QApplication([])
    if parent is None:
        app.setApplicationName("Vivian Vector Lab")
    errors = []

    class Page(QWebEnginePage):
        def acceptNavigationRequest(self, url, kind, main):
            return url.isLocalFile() and Path(url.toLocalFile()) in (HERE / "index.html", HERE / "panel.html")

        def javaScriptConsoleMessage(self, level, message, line, origin):
            if level == QWebEnginePage.JavaScriptConsoleMessageLevel.ErrorMessageLevel:
                errors.append((line, message[:160]))
                print("JS", line, message[:160], file=sys.stderr)

    class Bridge(QObject):
        frame = Signal(str)
        status = Signal(str)
        done = Signal(str)
        response = Signal(int, str)
        panelBusy = Signal()
        lab = None

        @Slot()
        def openLiveVectors(self) -> None:
            if parent is not None and live_vectors is not None:
                live_vectors()

        def experiment(self):
            if self.lab is None:
                self.lab = Lab(None, self.publish, self.status.emit)
            return self.lab

        @Slot()
        def openPanel(self):
            if not hasattr(view, "panel_view"):
                window = QWebEngineView(view)
                view.panel_view = window
                window.setWindowFlag(Qt.WindowType.Window, True)
                window.setAttribute(Qt.WidgetAttribute.WA_QuitOnClose, False)
                window.setPage(Page(profile, window))
                inner = QWebChannel(window.page())
                inner.registerObject("lab", self)
                window.page().setWebChannel(inner)
                window.resize(510, 690)
                url = QUrl.fromLocalFile(str(HERE / "panel.html"))
                url.setQuery("shell=1")
                window.setUrl(url)
                window.setWindowTitle("Vivian · 隔离联动窗口")
            view.panel_view.show()
            view.panel_view.raise_()
            view.panel_view.activateWindow()

        @Slot(int, str)
        def panel(self, request_id, message):
            self.panelBusy.emit()
            worker.submit(self.handle_panel, request_id, message)

        def handle_panel(self, request_id, message):
            try:
                data = json.loads(message)
                if self.lab is None and data.get("action") != "turn":
                    raise ValueError("请先写入本轮问答。")
                result = self.experiment().linked(data)
                self.response.emit(request_id, json.dumps(result, ensure_ascii=False, allow_nan=False))
                self.done.emit("")
            except Exception as exc:
                error = str(exc)[:120] if isinstance(exc, ValueError) else type(exc).__name__
                self.response.emit(request_id, json.dumps(dict(ok=False, error=error)))
                self.done.emit(error)

        def publish(self, value):
            value["time"] = datetime.now().strftime("%H:%M:%S")
            self.frame.emit(json.dumps(value, ensure_ascii=False, allow_nan=False))

        @Slot(str)
        def run(self, message):
            worker.submit(self.handle, message)

        def handle(self, message):
            try:
                data = json.loads(message)
                action = data["action"]
                if action == "add":
                    self.experiment().add(data["question"], data["answer"])
                elif self.lab is None:
                    raise ValueError("请先写入本轮问答。")
                elif action == "search":
                    self.lab.search(data["query"])
                elif action == "compare":
                    self.lab.compare(data["positive"], data["negative"])
                elif action == "undo":
                    self.lab.retract()
                else:
                    raise ValueError("未知操作")
                self.done.emit("")
            except (ValueError, RuntimeError) as exc:
                self.done.emit(str(exc)[:140])
            except Exception as exc:
                self.done.emit("操作失败 · " + type(exc).__name__)
                if smoke:
                    import traceback
                    traceback.print_exc()

    worker = ThreadPoolExecutor(max_workers=1, thread_name_prefix="vivian-lab")
    view = QWebEngineView(parent)
    if "--bench-hidpi" in sys.argv:
        view.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        view.setWindowFlags(Qt.WindowType.Tool | Qt.WindowType.WindowDoesNotAcceptFocus | Qt.WindowType.WindowTransparentForInput | Qt.WindowType.WindowStaysOnBottomHint)
        view.setWindowOpacity(0)
    # 独立的无痕 profile，不沿用宿主可能持久化的浏览器存储。
    profile = QWebEngineProfile(view)
    profile.setHttpCacheType(QWebEngineProfile.HttpCacheType.MemoryHttpCache)
    page = Page(profile, view)
    view.setPage(page)
    page.settings().setAttribute(QWebEngineSettings.WebAttribute.LocalContentCanAccessRemoteUrls, False)
    channel = QWebChannel(page)
    bridge = Bridge(channel)
    channel.registerObject("lab", bridge)
    from qa.M01.vector_lab.training_bridge import TrainingBridge
    training = TrainingBridge(view, None)
    channel.registerObject("training", training)
    from qa.M01.vector_lab.scope_bridge import ScopeBridge
    specialists = ScopeBridge(channel)
    channel.registerObject("specialists", specialists)
    page.setWebChannel(channel)
    view.resize(*((1435, 851) if "--bench-hidpi" in sys.argv else (1440, 900)))
    if parent is None:
        view.setMinimumSize(1040, 720)
    view.setWindowTitle("Vivian · 模型观察台")
    url = QUrl.fromLocalFile(str(HERE / "index.html"))
    if parent is not None:
        url.setQuery("embedded=1" + ("&specialists=1" if show_specialists else "") +
                     ("&liveVectors=1" if live_vectors is not None else ""))
    elif "--scope-check" in sys.argv:
        url.setQuery("specialists=1")
    elif smoke and not train_smoke:
        url.setQuery("vector=1")
    elif "--specialists" in sys.argv:
        url.setQuery("specialists=1")
    view.setUrl(url)

    def close_lab() -> None:
        if bridge.lab is not None:
            bridge.lab.close()
            bridge.lab = None

    closed = False

    def shutdown() -> None:
        nonlocal closed
        if closed:
            return
        closed = True
        specialists.close()
        training.close()
        # Lab 与 SQLite 连接只能在创建它们的工作线程中释放。
        worker.submit(close_lab).result()
        worker.shutdown(wait=True, cancel_futures=True)
        if hasattr(view, "panel_view"):
            view.panel_view.close()
        view.close()
        view.deleteLater()

    if parent is not None:
        view.shutdown = shutdown
        view.training = training
        view.sources = bridge
        view.errors = errors
        return view
    if "--scope-check" in sys.argv:
        from qa.M01.vector_lab.smoke import exercise_scope
        exercise_scope(view, app, errors)
    elif train_smoke:
        from qa.M01.vector_lab.train_smoke import exercise
        exercise(view, app, errors)
    elif bench:
        from qa.M01.vector_lab.benchmark import benchmark
        benchmark(view, app, errors)
    elif smoke:
        from qa.M01.vector_lab.smoke import exercise
        exercise(view, app, errors)
    if smoke:
        view.show()
    else:
        view.showMaximized()
    try:
        return app.exec()
    finally:
        shutdown()
        # 独立进程的事件循环已经退出，须在 QApplication 析构前释放页面和无痕配置。
        from PySide6.QtCore import QCoreApplication, QEvent
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        app.processEvents()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--smoke", action="store_true", help="离屏执行真实控件检查")
    parser.add_argument("--bench", action="store_true")
    parser.add_argument("--bench-hidpi", action="store_true")
    parser.add_argument("--train-smoke", action="store_true")
    parser.add_argument("--specialists",action="store_true",help="直接进入特化模型观察台")
    parser.add_argument("--scope-check",action="store_true",help="离屏复验特化模型控件")
    args = parser.parse_args()
    # Qt 与解释器临时目录单独隔离。实验内容始终由内存连接和匿名管道承载。
    scratch = WORK / ".scratch"
    scratch.mkdir(exist_ok=True)
    with TemporaryDirectory(dir=scratch, prefix="m01-qt-") as tmp:
        offscreen=args.smoke or args.bench or args.train_smoke or args.bench_hidpi or args.scope_check
        isolate(Path(tmp), offscreen, args.bench_hidpi)
        exit_code = start(None, offscreen, args.bench or args.bench_hidpi, args.train_smoke)
    raise SystemExit(exit_code)
