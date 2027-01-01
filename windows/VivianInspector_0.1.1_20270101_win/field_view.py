"""现场绘图器随监测台部署。仅接受已过滤的数值，不加载工作台代码。"""
from collections import deque
import json
from pathlib import Path

from PySide6.QtCore import QObject, Signal, Slot, QUrl
from PySide6.QtWebChannel import QWebChannel
from PySide6.QtWebEngineCore import QWebEnginePage, QWebEngineSettings
from PySide6.QtWebEngineWidgets import QWebEngineView


def _key(item: dict) -> tuple:
    return item["pid"], item["run"], item["link"]


class Relay(QObject):
    batch = Signal(str)
    specialistRequested = Signal()
    vectorsRequested = Signal()

    @Slot()
    def openSpecialists(self) -> None:
        # Navigation only. No input, model execution or workspace writes.
        self.specialistRequested.emit()

    def __init__(self, parent: QObject | None):
        super().__init__(parent)
        self._base = deque(maxlen=384)
        # Exactly one replaceable state per live connection, outside event history.
        self._spaces = {}
        self.streams = {name:deque(maxlen=192) for name in
                        ("llm","stage","predict","voicefit","vad","asr","whisper","cam","tts","capture","affect","motion")}
        self.serial = 0
        self.clients = []
        self.listening = False
        self.pending_vectors = False
        self.warning = ""

    def accept(self, packet: str) -> None:
        data = json.loads(packet)
        clients = [c for c in data.get("clients", []) if c["source"] == "live"]
        warning = data.get("error", "")
        changed = self.clients != clients or self.warning != warning
        self.warning = warning
        active = set(map(_key, clients))
        self.clients = clients
        queues = (self._base, *self.streams.values())
        if changed:
            self._spaces = {k:v for k,v in self._spaces.items() if k in active}
            for queue in queues:
                keep = [entry for entry in queue if _key(entry[1]) in active]
                queue.clear()
                queue.extend(keep)
        subset = []
        for r in data.get("rows", []):
            name=r["channel"]
            if (r["source"]!="live" or _key(r) not in active or
                    (name not in self.streams and name not in ("bge","memory","search","agent","vector"))):
                continue
            old = self._spaces.get(_key(r))
            if name == "vector" and old and r["seq"] <= old[1]["seq"]:
                continue
            switched = name == "vector" and old and r["values"]["epoch"] != old[1]["values"]["epoch"]
            created = name == "agent" and r["phase"] == "created"
            if created or switched:
                self._spaces.pop(_key(r), None)
                for queue in queues:
                    keep = [entry for entry in queue if _key(entry[1])!=_key(r)]
                    queue.clear()
                    queue.extend(keep)
                subset=[v for v in subset if _key(v)!=_key(r)]
            self.serial+=1
            if name == "vector":
                self._spaces[_key(r)] = self.serial, r
                subset = [v for v in subset if v["channel"] != "vector" or _key(v) != _key(r)]
            else:
                self.streams.get(name,self._base).append((self.serial,r))
            subset.append(r)
        if self.listening and (changed or subset):
            self._publish(subset)

    def _publish(self, rows: list) -> None:
        self.batch.emit(json.dumps(dict(clients=self.clients, rows=rows, error=self.warning), separators=(",", ":")))

    @Slot()
    def subscribe(self) -> None:
        self.listening = True
        self._publish(self.rows)
        if self.pending_vectors:
            self.show_vectors()

    def show_vectors(self) -> None:
        self.pending_vectors = not self.listening
        if self.listening:
            self.vectorsRequested.emit()

    @property
    def rows(self):
        combined = sorted(item for queue in (self._base, *self.streams.values(), self._spaces.values())
                          for item in queue)
        return [r for _,r in combined]

    def clear(self) -> None:
        self._base.clear()
        self._spaces.clear()
        for queue in self.streams.values():
            queue.clear()
        if self.listening:
            self.batch.emit(json.dumps(dict(clients=[],rows=[])))
            self._publish([])


def open_field(parent: QWebEngineView, relay: Relay) -> QWebEngineView:
    path = Path(__file__).resolve().parent / "field/index.html"
    if not (path.parent / "field.js").is_file():
        raise ValueError("缺少监测器的 field 现场绘图组件。独立实验仍可打开。")
    view = QWebEngineView(parent)
    view.errors = []

    class Page(QWebEnginePage):
        def acceptNavigationRequest(self, url, kind, main):
            return url.isLocalFile() and Path(url.toLocalFile()) == path

        def javaScriptConsoleMessage(self, level, message, line, origin):
            if level == QWebEnginePage.JavaScriptConsoleMessageLevel.ErrorMessageLevel:
                view.errors.append((line, message[:160]))

    page = Page(parent.page().profile(), view)
    page.settings().setAttribute(QWebEngineSettings.WebAttribute.LocalContentCanAccessRemoteUrls, False)
    channel = QWebChannel(page)
    channel.registerObject("observations", relay)
    page.setWebChannel(channel)
    view.setPage(page)
    url = QUrl.fromLocalFile(str(path))
    url.setQuery("embedded=1&field=1")
    view.setUrl(url)
    return view
