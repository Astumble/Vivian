"""Vivian version inspector and live inference bench. No HTTP server."""
import json
import os
from pathlib import Path
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
import base64
import io
import wave
from uuid import uuid4

BASE = Path(__file__).resolve().parent
sys.path.insert(0,str(BASE))
from inspector import Library
from runtime import ROOT, PYTHON, run_model
from watch import Watch
from stream import PIPE, Receiver
from field_view import Relay, open_field

from PySide6.QtCore import QObject, Signal, Slot, QTimer, QUrl
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication, QFileDialog, QMessageBox
from PySide6.QtWebChannel import QWebChannel
from PySide6.QtWebEngineCore import QWebEnginePage, QWebEngineProfile, QWebEngineSettings
from PySide6.QtWebEngineWidgets import QWebEngineView


COMPARE_DB = BASE / "data" / "adjacent.sqlite"


def selected_audio(path: Path) -> str:
    """Read a bounded local PCM sample. Drop metadata before handing it to the child."""
    message = "请选择 2 MiB 以内、0.45 至 10 秒、8 至 48 kHz 的 16 位单声道或双声道 PCM WAV。"
    try:
        if not path.is_file() or path.stat().st_size > 2*1024**2:
            raise ValueError(message)
        with path.open("rb") as f:
            data=f.read(2*1024**2+1)
        if len(data)>2*1024**2:
            raise ValueError(message)
        with wave.open(io.BytesIO(data)) as src:
            n,rate,ch=src.getnframes(),src.getframerate(),src.getnchannels()
            if (src.getsampwidth()!=2 or ch not in (1,2) or src.getcomptype()!="NONE" or
                    not 8000<=rate<=48000 or not 0.45*rate<=n<=10*rate):
                raise ValueError(message)
            frames=src.readframes(n)
            if len(frames)!=2*ch*n:
                raise ValueError(message)
        clean=io.BytesIO()
        with wave.open(clean,"wb") as dst:
            dst.setparams((ch,2,rate,n,"NONE",""))
            dst.writeframes(frames)
        return base64.b64encode(clean.getvalue()).decode("ascii")
    except (ValueError,OSError,wave.Error,EOFError,OverflowError):
        raise ValueError(message) from None


def dumps(value):
    return json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(',',':'))


def save_report(data, path):
    raw = (BASE/'view.html').read_text('utf-8')
    public = {k:v for k,v in data.items() if k not in ('source','oldSource')}
    public['history'] = [h for h in data['history'] if h['id'] in (data['start'],data['end'])]
    embed = dumps(public).replace('<','\\u003c').replace('>','\\u003e').replace('&','\\u0026')
    raw = raw.replace('<link rel="stylesheet" href="style.css">','<style>'+(BASE/'style.css').read_text('utf-8')+'</style>')
    raw = raw.replace('<script src="qrc:///qtwebchannel/qwebchannel.js"></script>', '')
    raw = raw.replace('<link rel="stylesheet" href="monitor.css">','')
    raw = raw.replace('<link rel="stylesheet" href="single_view.css">','')
    for script in ('field/scope_charts.js','field/specialists.js','single_view.js','plots.js', 'tracks.js', 'live.js', 'monitor.js'):
        raw = raw.replace(f'<script src="{script}"></script>', '')
    raw = raw.replace('<script src="workspace.js"></script>', '<script>'+(BASE/'workspace.js').read_text('utf-8')+'</script>')
    raw = '\n'.join(line for line in raw.splitlines() if not line.startswith('<script src="../'))
    raw = raw.replace('<title>Vivian · 版本与模型测试台</title>','<title>Vivian · 版本文件对比报告</title>')
    raw = raw.replace('<script src="app.js"></script>',
                      '<script>window.snapshot='+embed+'</script><script>'+(BASE/'app.js').read_text('utf-8')+'</script>')
    Path(path).write_text(raw,'utf-8')


class Bridge(QObject):
    message = Signal(str)
    pulse = Signal(str)
    refresh = Signal()
    def __init__(self, view, db):
        super().__init__(view)
        self.view, self.book = view, Library(db, adjacent=True)
        self.audio_b64 = None
        self.pool = ThreadPoolExecutor(1)
        self.sync = ThreadPoolExecutor(1)
        self.cancel = threading.Event()
        self.weights = {}
        self.trust = {ROOT.resolve()}
        self.busy = self.polling = False
        self.state = self.watch = self.lab = None
        self.watching = False
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.tick)
        self.refresh.connect(self.tick)
        self.timer.setInterval(2000)
        if Path(db).resolve() == COMPARE_DB.resolve():
            self.receiver = Receiver(parent=self)
        else:
            self.receiver = Receiver(f"{PIPE}-check-{os.getpid()}", self)
        self.receiver.batch.connect(self.pulse)
        self.field = self.experiment_view = None
        self.live_feed = Relay(self)
        self.live_feed.specialistRequested.connect(self._open_specialists)
        self.receiver.batch.connect(self.live_feed.accept)

        self.experiment = uuid4().hex[:12]
        self.local_seq = 0

    def emit(self, kind, **values):
        self.message.emit(dumps(dict(kind=kind,**values)))

    def tick(self):
        if self.watch and not self.polling:
            self.polling = True
            self.sync.submit(self.poll, self.watch, self.weights.copy())

    def poll(self, watcher, weights):
        try:
            status = watcher.poll(weights)
            if watcher is self.watch and weights==self.weights:
                self.emit('sync', **status)
        finally:
            self.polling = False

    def show(self, start=None, end=None):
        items = self.book.history()
        self.audio_b64=None
        if not items:
            # An unsaved working tree can be tested without an import or access to old runs.
            state = dict(start=0,end=0,source=str(ROOT),oldSource="",rows=[],same=0,skipped={},
                         history=[dict(id=0,name=ROOT.name,stamp="",total=0)],unsaved=True)
            # A live-only session must not open or index any paired installation.
            watch = Watch({"source":str(ROOT)}, adjacent=True, lazy_baseline=True)
        else:
            if end is None:
                end = items[0]['id']
                start = items[1]['id'] if len(items)>1 else 0
            state = self.book.compare(start, end)
            watch = Watch(self.book.read(end), adjacent=True)
        self.weights = {}
        self.state = state
        self.watch = watch
        self.emit('data',data=state)
        if self.watching:
            self.refresh.emit()

    def import_path(self, path, base=None):
        last = 0
        def progress(i,n,p):
            nonlocal last
            if self.cancel.is_set():
                raise InterruptedError('本次导入已取消，历史未改变。')
            if time.monotonic()-last>.13:
                last = time.monotonic()
                self.emit('progress',i=i,n=n,path=p)
        key = self.book.capture(path,progress)
        if base is not None and base in {h['id'] for h in self.book.history()}:
            self.show(base,key)
        else:
            self.show()

    def run(self, payload):
        tasks = payload['tasks']
        folder = Path(self.state['source'])
        for order, (key,value) in enumerate(tasks):
            if self.cancel.is_set():
                break
            self.emit('begin',key=key,order=order+1,n=len(tasks))
            def update(event):
                self.emit('event',key=key,**event)
            try:
                current = Watch(dict(source=str(folder)), adjacent=True)
                before = current.poll(self.weights)
                if 'error' in before:
                    raise RuntimeError(before['error'])
                audio = None
                if key in ("asr","whisper","cam","vad") and value=="本次选定 WAV":
                    if payload.get("use_audio") is not True or not self.audio_b64:
                        raise ValueError("请重新选择本次的 WAV。")
                    audio=self.audio_b64
                result = run_model(folder,key,value,update,self.weights,self.cancel.is_set,audio_b64=audio)
                after = Watch(dict(source=str(folder)), adjacent=True).poll(self.weights)
                if before['revision']!=after.get('revision'):
                    raise RuntimeError('测试期间项目发生了变化，本轮结果作废，请重新测试。')
                if not self.cancel.is_set():
                    self.emit('result', data=dict(result,revision=before['revision']))
            except Exception as exc:
                self.emit('failed',key=key,reason=str(exc)[:300] or type(exc).__name__)
            if self.cancel.is_set():
                self.emit('failed',key=key,reason='测试已停止')
                break
        self.refresh.emit()

    def worker(self, action, payload):
        try:
            if action=='load':
                self.show()
            elif action=='compare':
                self.show(payload['start'],payload['end'])
            elif action=='import':
                self.import_path(payload)
            elif action=='sync':
                self.import_path(self.state['source'],self.state['end'])
            elif action=='test':
                self.run(payload)
            elif action=='export':
                save_report(self.state,payload)
                self.emit('notice',text='已导出文件对比报告')
        except Exception as exc:
            self.emit('error',text=str(exc)[:450] or type(exc).__name__)
        finally:
            self.busy = False
            self.emit('done',action=action)

    def allowed(self):
        folder = Path(self.state['source'])
        if not folder.is_dir() or not (folder/'app').is_dir():
            self.emit('error',text='请选择可信的 Vivian 本机项目目录。ZIP 不执行模型。')
            return False
        if folder.resolve() not in self.trust:
            answer = QMessageBox.question(self.view,'仅运行你信任的本机项目',
                f'本次实测会执行以下目录中的 Python 代码。请确认来源可信。\n{folder}\n允许在本窗口实测该项目吗？',
                QMessageBox.Yes|QMessageBox.No,QMessageBox.No)
            if answer!=QMessageBox.Yes:
                return False
            self.trust.add(folder.resolve())
        return True

    def _open_specialists(self) -> None:
        if self.field and self.field is self.lab and self.field.isVisible():
            self.emit("openSpecialists")

    def display_lab(self, visible: bool, field: bool = False, *, specialists=False, vectors=False) -> None:
        if not visible:
            if self.lab:
                self.lab.hide()
            return
        if self.lab:
            self.lab.hide()
        if field:
            if not self.field:
                self.field = open_field(self.view, self.live_feed)
            self.lab = self.field
            self.receiver.probe()
            if vectors:
                self.live_feed.show_vectors()
        elif self.experiment_view:
            self.lab = self.experiment_view
            if specialists:
                self.lab.page().runJavaScript("window.M01?.open()")
        else:
            # 只嵌入配套的工作版本。历史目录、ZIP 和任意导入的代码不参与此处装配。
            if not (ROOT/'qa/M01/vector_lab/run.py').is_file():
                raise ValueError('缺少配套 Vivian 0.8.3 的 M01 观察台。')
            # Only the explicitly paired experiment needs the Agent's model packages.
            dependencies = str(ROOT / ".venv/Lib/site-packages")
            if dependencies not in sys.path:
                sys.path.append(dependencies)
            sys.path[:0]=[str(ROOT/item) for item in (".","app/src","app","harness/python/sdk/src")]
            from qa.M01.vector_lab import run
            if run.WORK.resolve()!=ROOT.resolve():
                raise RuntimeError("M01 路径与配套版本不一致")
            options = {"show_specialists": specialists, "live_vectors": lambda: self.emit("openVectors")}
            self.lab=self.experiment_view=run.start(None,False,parent=self.view,memory_only=True,**options)
            self.lab.training.event.connect(self._lab_training)
            self.lab.sources.frame.connect(self._lab_memory)
        self.view.fit_lab()
        self.lab.show()
        self.lab.raise_()

    def _experiment(self, channel, phase, values, pid):
        self.local_seq+=1
        row=dict(channel=channel,phase=phase,values=values,run=self.experiment,seq=self.local_seq,
                 group="",pid=pid,time=round(time.time()*1000),source="lab")
        self.pulse.emit(dumps(dict(rows=[row])))

    @Slot(str)
    def _lab_training(self, raw):
        data=json.loads(raw)
        training=self.experiment_view.training
        proc=training.proc
        if not proc or data["epoch"]!=training.serial:
            return
        if data.get("mode")=="ready":
            self._experiment("tiny","done",{},proc.pid)
        if frame:=data.get("frame"):
            metric=frame["metrics"][-1] if frame["metrics"] else {}
            self._experiment("tiny","delta" if frame["text"] else "update",
                             dict(steps=frame["step"],loss=metric.get("train_loss"),val=metric.get("val_loss"),
                                  grad=metric.get("grad"),delta=metric.get("delta")),proc.pid)

    @Slot(str)
    def _lab_memory(self, raw):
        frame=json.loads(raw)
        self._experiment("memory","done",dict(count=len(frame["nodes"]),updates=frame["updates"],
                         ms=frame["ms"],scores=[x["score"] for x in frame["hits"]]),os.getpid())

    @Slot(str)
    def command(self, raw):
        action = ''
        try:
            msg = json.loads(raw)
            action = msg['action']
            if action=='watch':
                # Project inventory belongs to comparison/model pages. Live charts use the pipe.
                self.watching = msg.get('visible') is True
                if self.watching:
                    self.timer.start()
                    self.tick()
                else:
                    self.timer.stop()
                return
            if action=='connect':
                self.receiver.start()
                self.receiver.last=None
                return
            if action=='embed':
                self.display_lab(msg.get("open") is True, msg.get("source")=="field",
                                 specialists=msg.get("specialists") is True and msg.get("source")=="lab",
                                 vectors=msg.get("vectors") is True)
                return
            if action=="clear_live":
                self.receiver.discard_live()
                self.live_feed.clear()
                return
            if action=='cancel':
                self.cancel.set()
                return
            if self.busy:
                return
            if action=="clear_audio":
                self.audio_b64=None
                return
            if action=="pick_audio":
                self.audio_b64=None
                path=QFileDialog.getOpenFileName(self.view,"选择仅供本轮本机测试的音频","","PCM 音频 (*.wav)")[0]
                try:
                    if path:
                        self.audio_b64=selected_audio(Path(path))
                    self.emit("audio",ok=bool(self.audio_b64),message="本次选定 WAV" if path else "已取消选择")
                except ValueError as exc:
                    self.emit("audio",ok=False,message=str(exc))
                return
            if action in ('folder','zip'):
                parent = str(ROOT.parent)
                path = (QFileDialog.getExistingDirectory(self.view,'选择一个项目版本',parent) if action=='folder'
                        else QFileDialog.getOpenFileName(self.view,'选择 ZIP',parent,'项目包 (*.zip)')[0])
                if path:
                    self.submit('import',path)
            elif action=='sync':
                self.submit('sync',None)
            elif action=='export':
                file = QFileDialog.getSaveFileName(self.view,'导出文件清单',str(BASE/'版本对比.html'),'网页 (*.html)')[0]
                if file:
                    self.submit(action,file)
            elif action=='detail':
                i = msg['index']
                row = self.state['rows'][i]
                self.emit('detail',index=i,text=self.book.detail(self.state['start'],self.state['end'],row['path']))
            elif action=='weight' and msg['key'] in ('stage','predict'):
                key = msg['key']
                if msg.get('reset'):
                    self.weights.pop(key,None)
                else:
                    name = 'active.json' if key=='stage' else 'network.json'
                    path = QFileDialog.getExistingDirectory(self.view,'选择包含 '+name+' 的文件夹',str(ROOT.parent))
                    if not path:
                        return
                    if not (Path(path)/name).is_file():
                        raise ValueError('文件夹里需要包含 '+name)
                    self.weights[key] = path
                self.tick()
            elif action=='test':
                if self.allowed():
                    self.submit(action,msg)
            elif action in ('load','compare'):
                self.submit(action,msg)
        except Exception as exc:
            self.emit('error',action=action,text=str(exc))

    def submit(self, action, payload):
        if not self.busy:
            self.busy = True
            self.cancel.clear()
            self.emit('busy',action='import' if action=='sync' else action)
            self.pool.submit(self.worker,action,payload)

    def close(self):
        self.receiver.close()
        if self.field:
            self.field.close()
        if self.experiment_view:
            self.experiment_view.shutdown()
        self.audio_b64=None
        self.live_feed.clear()
        self.timer.stop()
        self.cancel.set()
        self.sync.shutdown(wait=True,cancel_futures=True)
        self.pool.shutdown(wait=True,cancel_futures=True)


class Page(QWebEnginePage):
    def acceptNavigationRequest(self,url,*args):
        return url.isLocalFile() and Path(url.toLocalFile())==BASE/'view.html'

    def javaScriptConsoleMessage(self,level,message,line,source):
        if sys.stderr:
            print('JS',line,message[:200],file=sys.stderr)


class View(QWebEngineView):
    def fit_lab(self) -> None:
        if getattr(self,'bridge',None) and self.bridge.lab:
            lab = self.bridge.lab
            width = 850 if lab is self.bridge.field else 1050
            zoom = min(1., self.width()/width, (self.height()-65)/705)
            lab.setZoomFactor(zoom)
            lab.setGeometry(0,65,self.width(),self.height()-65)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.fit_lab()

    def dragEnterEvent(self,e):
        if e.mimeData().hasUrls() and len(e.mimeData().urls())==1:
            e.acceptProposedAction()

    def dropEvent(self,e):
        path = e.mimeData().urls()[0].toLocalFile()
        if path:
            self.bridge.submit('import',path)
            e.acceptProposedAction()


class MonitorInstance:
    """One receiver per Windows logon and discovery namespace. Other launches only wake its view."""
    def __init__(self, name):
        import ctypes
        from ctypes import wintypes
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.CreateEventW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.BOOL, wintypes.LPCWSTR]
        kernel.CreateEventW.restype = wintypes.HANDLE
        kernel.SetEvent.argtypes = kernel.CloseHandle.argtypes = [wintypes.HANDLE]
        kernel.SetEvent.restype = kernel.CloseHandle.restype = wintypes.BOOL
        kernel.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
        kernel.WaitForSingleObject.restype = wintypes.DWORD
        self.kernel = kernel
        self.notifier = None
        ctypes.set_last_error(0)
        self.handle = kernel.CreateEventW(None, False, False, "Local\\" + name + "-window")
        error = ctypes.get_last_error()
        if not self.handle:
            raise ctypes.WinError(error)
        self.primary = error != 183  # ERROR_ALREADY_EXISTS
        if not self.primary and not kernel.SetEvent(self.handle):
            error = ctypes.get_last_error()
            kernel.CloseHandle(self.handle)
            raise ctypes.WinError(error)

    def listen(self, wake):
        # Zero timeout: never hold the Qt thread waiting for another launch.
        def check():
            if self.kernel.WaitForSingleObject(self.handle, 0) == 0:
                wake()
        self.notifier = QTimer()
        self.notifier.timeout.connect(check)
        self.notifier.start(250)
        check()

    def __enter__(self):
        return self

    def __exit__(self, *args):
        if self.notifier is not None:
            self.notifier.stop()
            self.notifier = None
        self.kernel.CloseHandle(self.handle)


def main(db, check=None):
    if sys.platform == "win32" and Path(db).resolve() == COMPARE_DB.resolve():
        with MonitorInstance(PIPE) as instance:
            if not instance.primary:
                return 0
            return _run_window(db, check, instance)
    return _run_window(db, check, None)


def _run_window(db, check, instance):
    # Qt's shared D3D surfaces can lose their context while swapping two WebEngine views.
    # Keep WebGL available and respect any flags explicitly supplied by the caller.
    os.environ.setdefault("QTWEBENGINE_CHROMIUM_FLAGS",
                          "--no-proxy-server --disable-background-networking" +
                          (" --disable-gpu-compositing" if sys.platform=="win32" else ""))
    app = QApplication([])
    app.setApplicationName('Vivian Inspector')
    view = View()
    view.setWindowTitle('Vivian 版本与模型测试台 0.1.1')
    view.setWindowIcon(QIcon(str(BASE/'mark.ico')))
    view.resize(1340,860)
    view.setMinimumSize(680,560)
    profile = QWebEngineProfile(view)
    profile.setHttpCacheType(QWebEngineProfile.HttpCacheType.NoCache)
    profile.setPersistentCookiesPolicy(QWebEngineProfile.PersistentCookiesPolicy.NoPersistentCookies)
    page = Page(profile,view)
    page.settings().setAttribute(QWebEngineSettings.LocalContentCanAccessRemoteUrls,False)
    view.setPage(page)
    channel = QWebChannel(page)
    view.bridge = Bridge(view,db)
    channel.registerObject('inspector',view.bridge)
    page.setWebChannel(channel)
    view.setAcceptDrops(True)
    view.setUrl(QUrl.fromLocalFile(str(BASE/'view.html')))
    if instance:
        def wake():
            if view.isMinimized():
                view.showNormal()
            elif not view.isVisible():
                view.show()
            view.raise_()
            view.activateWindow()
        instance.listen(wake)
    view.show()
    if check:
        check(app,view)
    try:
        return app.exec()
    finally:
        view.bridge.close()
        view.close()


if __name__=='__main__':
    try:
        raise SystemExit(main(COMPARE_DB))
    except Exception as exc:
        import ctypes
        ctypes.windll.user32.MessageBoxW(0,str(exc),'Vivian 测试台启动失败',16)
        raise
