"""Vivian version inspector and live inference bench. No HTTP server."""
import json
import os
from pathlib import Path
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor

BASE = Path(__file__).resolve().parent
sys.path.insert(0,str(BASE))
from inspector import Library
from runtime import ROOT, PYTHON, run_model
from watch import Watch

from PySide6.QtCore import QObject, Signal, Slot, QTimer, QUrl
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication, QFileDialog, QMessageBox
from PySide6.QtWebChannel import QWebChannel
from PySide6.QtWebEngineCore import QWebEnginePage, QWebEngineProfile, QWebEngineSettings
from PySide6.QtWebEngineWidgets import QWebEngineView


def dumps(value):
    return json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(',',':'))


def save_report(data, path):
    raw = (BASE/'view.html').read_text('utf-8')
    public = {k:v for k,v in data.items() if k not in ('source','oldSource')}
    public['history'] = [h for h in data['history'] if h['id'] in (data['start'],data['end'])]
    embed = dumps(public).replace('<','\\u003c').replace('>','\\u003e').replace('&','\\u0026')
    raw = raw.replace('<link rel="stylesheet" href="style.css">','<style>'+(BASE/'style.css').read_text('utf-8')+'</style>')
    raw = raw.replace('<script src="qrc:///qtwebchannel/qwebchannel.js"></script>', '')
    raw = '\n'.join(line for line in raw.splitlines() if not line.startswith('<script src="../'))
    raw = raw.replace('<title>Vivian · 版本与模型测试台</title>','<title>Vivian · 版本文件对比报告</title>')
    raw = raw.replace('<script src="app.js"></script>',
                      '<script>window.snapshot='+embed+'</script><script>'+(BASE/'app.js').read_text('utf-8')+'</script>')
    Path(path).write_text(raw,'utf-8')


class Bridge(QObject):
    message = Signal(str)
    refresh = Signal()
    def __init__(self, view, db):
        super().__init__(view)
        self.view, self.book = view, Library(db)
        self.pool = ThreadPoolExecutor(1)
        self.sync = ThreadPoolExecutor(1)
        self.cancel = threading.Event()
        self.weights = {}
        self.trust = {ROOT.resolve()}
        self.busy = self.polling = False
        self.state = self.watch = self.lab = None
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.tick)
        self.refresh.connect(self.tick)
        self.timer.start(2000)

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
        if not items:
            self.emit('empty')
            return
        if end is None:
            end = items[0]['id']
            start = items[1]['id'] if len(items)>1 else 0
        state = self.book.compare(start, end)
        watch = Watch(self.book.read(end))
        self.weights = {}
        self.state = state
        self.watch = watch
        self.emit('data',data=state)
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
        if base is not None:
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
                before = Watch(self.book.read(self.state['end'])).poll(self.weights)
                if 'error' in before:
                    raise RuntimeError(before['error'])
                result = run_model(folder,key,value,update,self.weights,self.cancel.is_set)
                after = Watch(self.book.read(self.state['end'])).poll(self.weights)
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

    def launch_lab(self):
        if self.lab and self.lab.poll() is None:
            self.emit('notice',text='实时观察台已打开，请切换至该窗口。')
            return
        folder = Path(self.state['source'])
        if not (folder/'qa/M01/vector_lab/run.py').is_file():
            raise ValueError('这个版本没有 M01 观察台。')
        self.lab = subprocess.Popen([str(PYTHON),'-I','-B','-X','utf8',str(BASE/'live_lab.py'),str(folder)],
                                    cwd=BASE,creationflags=subprocess.CREATE_NO_WINDOW)
        self.emit('notice',text='正在打开 M01 实时观察台')
        QTimer.singleShot(3800,self.check_lab)

    def check_lab(self):
        if self.lab and self.lab.poll() not in (None,0):
            self.emit('error',text='M01 观察台启动失败，请检查本机 Qt 和 Python 环境。')

    @Slot(str)
    def command(self, raw):
        try:
            msg = json.loads(raw)
            action = msg['action']
            if action=='cancel':
                self.cancel.set()
                return
            if self.busy:
                return
            if action in ('folder','zip'):
                parent = str(BASE.parent)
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
                    path = QFileDialog.getExistingDirectory(self.view,'选择包含 '+name+' 的文件夹',str(BASE.parent))
                    if not path:
                        return
                    if not (Path(path)/name).is_file():
                        raise ValueError('文件夹里需要包含 '+name)
                    self.weights[key] = path
                self.tick()
            elif action in ('test','lab'):
                if self.allowed():
                    if action=='lab':
                        self.launch_lab()
                    else:
                        self.submit(action,msg)
            elif action in ('load','compare'):
                self.submit(action,msg)
        except Exception as exc:
            self.emit('error',text=str(exc))

    def submit(self, action, payload):
        if not self.busy:
            self.busy = True
            self.cancel.clear()
            self.emit('busy',action='import' if action=='sync' else action)
            self.pool.submit(self.worker,action,payload)

    def close(self):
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
    def dragEnterEvent(self,e):
        if e.mimeData().hasUrls() and len(e.mimeData().urls())==1:
            e.acceptProposedAction()

    def dropEvent(self,e):
        path = e.mimeData().urls()[0].toLocalFile()
        if path:
            self.bridge.submit('import',path)
            e.acceptProposedAction()


def main(db,check=None):
    app = QApplication([])
    app.setApplicationName('Vivian Inspector')
    view = View()
    view.setWindowTitle('Vivian 版本与模型测试台 0.1.0')
    view.setWindowIcon(QIcon(str(BASE/'mark.ico')))
    view.resize(1340,860)
    view.setMinimumSize(880,640)
    profile = QWebEngineProfile(view)
    page = Page(profile,view)
    page.settings().setAttribute(QWebEngineSettings.LocalContentCanAccessRemoteUrls,False)
    view.setPage(page)
    channel = QWebChannel(page)
    view.bridge = Bridge(view,db)
    channel.registerObject('inspector',view.bridge)
    page.setWebChannel(channel)
    view.setAcceptDrops(True)
    view.setUrl(QUrl.fromLocalFile(str(BASE/'view.html')))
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
        raise SystemExit(main(BASE/'data/history.sqlite'))
    except Exception as exc:
        import ctypes
        ctypes.windll.user32.MessageBoxW(0,str(exc),'Vivian 测试台启动失败',16)
        raise
