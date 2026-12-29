"""Use the original M01 window with a training-only input channel and no replay source."""
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

source = Path(sys.argv[1]).resolve()
sys.path.insert(0,str(source))
from qa.M01.vector_lab import run

with TemporaryDirectory(prefix='VivianLab-') as work:
    root = Path(work)
    run.isolate(root, False)
    from qa.M01.vector_lab import training_bridge
    from PySide6.QtCore import Slot, QTimer
    training_bridge.TRAINING_ROOT = Path(__file__).resolve().parents[2]/'Simulation_Training_LLM_of_CPU'

    class Realtime(training_bridge.TrainingBridge):
        def __init__(self, view, work):
            super().__init__(view, work)
            view.loadFinished.connect(self.loaded)
            if '--check' in sys.argv:
                from PySide6.QtWidgets import QApplication
                QTimer.singleShot(90000, lambda:QApplication.instance().exit(2))

        def loaded(self, ok):
            self.view.setWindowTitle('Vivian · M01 实时观察  /  '+source.name)
            self.view.page().runJavaScript("""
              for (const id of ['demo','loadTrace']) document.getElementById(id).hidden=true;
              document.getElementById('sourceInfo').textContent='仅本轮实时数据';
            """)
            if '--check' in sys.argv:
                QTimer.singleShot(1000, lambda:self.view.page().runJavaScript("document.getElementById('trainStart').click()"))
                self.event.connect(self.test_event)

        def test_event(self, raw):
            import json
            item = json.loads(raw)
            if item.get('mode')=='ready':
                QTimer.singleShot(600,lambda:self.view.page().runJavaScript(
                    "[labInspect.frames.length, labInspect.current?.step, document.getElementById('demo').hidden].join(',')",
                    self.report))

        def report(self, data):
            print('LIVE LAB',data, flush=True)
            from PySide6.QtWidgets import QApplication
            QApplication.instance().exit(0 if data=='31,120,true' else 1)

        @Slot(str)
        def command(self, name):
            if name in ('train','stop'):
                super().command(name)
            else:
                self.open_trace(None)

        def open_trace(self, *args, **kwargs):
            self.emit(self.serial, mode='stopped',source='仅本轮实时数据',reset=True,
                      status='等待开始训练')

    training_bridge.TrainingBridge = Realtime
    if '--check' in sys.argv:
        import os
        os.environ.update(QT_QPA_PLATFORM='offscreen', QTWEBENGINE_CHROMIUM_FLAGS='--disable-gpu --single-process')
    code = run.start(root,False)
    sys.exit(code)
