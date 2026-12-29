"""Standalone M01 tab. Reuse the inspector's offline worker and its validated event stream."""
from concurrent.futures import ThreadPoolExecutor
import importlib.util
import json
from pathlib import Path
import threading

from PySide6.QtCore import QObject, QTimer, Signal, Slot

WORK = Path(__file__).resolve().parents[3]
INSPECTOR = WORK.parent / "VivianInspector_0.1.0_20261229_win"


class ScopeBridge(QObject):
    message = Signal(str)

    def __init__(self, parent):
        super().__init__(parent)
        self.pool = ThreadPoolExecutor(1)
        self.cancel = threading.Event()
        self.busy = False
        self.last = {}
        self.runtime = None
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.check)
        self.timer.start(2000)

    def load(self):
        if self.runtime is None:
            script = INSPECTOR/'runtime.py'
            if not script.is_file():
                raise FileNotFoundError(f'请保留工作版同级的 {INSPECTOR.name} 目录。')
            spec = importlib.util.spec_from_file_location('vivian_inspector_runtime',script)
            engine = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(engine)
            self.runtime = engine
        return self.runtime

    def publish(self,kind,key,**event):
        self.message.emit(json.dumps(dict(kind=kind,key=key,**event),
                                    ensure_ascii=False,allow_nan=False,separators=(',',':')))

    @Slot(str,str)
    def test(self,key,value):
        if self.busy:
            return
        self.busy = True
        self.cancel.clear()
        self.publish('begin',key,input=value)
        self.pool.submit(self._test,key,value)

    def _test(self,key,value):
        try:
            engine = self.load()
            def update(event):
                self.publish('event',key,**event)
            result = engine.run_model(WORK,key,value,update,cancel=self.cancel.is_set)
            if self.cancel.is_set():
                raise InterruptedError('测试已停止')
            self.last[key] = result['token']
            result.pop('audio',None)
            self.publish('result',key,data=result)
        except Exception as exc:
            self.last.pop(key,None)
            self.publish('failed',key,reason=str(exc)[:240] or type(exc).__name__)
        finally:
            self.busy = False

    def check(self):
        if self.busy or not self.last:
            return
        try:
            inventory = self.load().inventory(WORK)
        except (OSError,ValueError):
            inventory = {}
        for key,token in list(self.last.items()):
            if inventory.get(key,{}).get('token')!=token:
                self.last.pop(key,None)
                self.publish('failed',key,reason='模型文件已变动，请重新测试。')

    @Slot()
    def stop(self):
        self.cancel.set()

    def close(self):
        self.timer.stop()
        self.stop()
        self.pool.shutdown(wait=True,cancel_futures=True)
