"""统一工作台实测。真实训练后旋转两幅图，记录实际绘制频率和慢帧。"""
from pathlib import Path
import os
import subprocess
import sys
import tempfile

BASE = Path(__file__).resolve().parent
sys.path.insert(0,str(BASE))
from runtime import environment, ROOT


def exercise(app: object, view: object) -> None:
    from PySide6.QtCore import QTimer
    from qa.M01.vector_lab.benchmark import benchmark
    view.resize(1435,916)
    steps = [
        ("landing", "typeof monitorUI==='object' && tab==='monitor'", "go('labSpace')"),
        ("empty", "typeof labInspect!=='undefined'&&!labInspect.frames.length", "$('trainStart').click()"),
        ("training", "labInspect.mode==='ready'&&labInspect.frames.length===31", "$('toVector').click()"),
        ("vector", "scene.drawn.length===56&&!busy", ""),
    ]

    def poll():
        name, condition, action = steps[0]
        target = view if name=="landing" else view.bridge.lab
        if target is None:
            QTimer.singleShot(200,poll)
            return
        def handle(ok):
            if ok:
                steps.pop(0)
                if not steps:
                    benchmark(target,app)
                    return
                target.page().runJavaScript(action)
            QTimer.singleShot(250,poll)
        target.page().runJavaScript("(()=>{try{return !!("+condition+")}catch{return false}})()",handle)
    QTimer.singleShot(900,poll)
    QTimer.singleShot(105000,lambda:app.exit(4))


if __name__=="__main__":
    if sys.argv[1:]==["--worker"]:
        home=Path(os.environ["TMP"])
        sys.path.append(str(ROOT))
        from desktop import main, View
        from PySide6.QtCore import Qt

        class HiddenView(View):
            def show(self) -> None:
                self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating,True)
                self.setWindowFlags(Qt.WindowType.Tool | Qt.WindowType.WindowDoesNotAcceptFocus |
                                    Qt.WindowType.WindowTransparentForInput)
                self.setWindowOpacity(0)
                super().show()

        import desktop
        desktop.View=HiddenView
        raise SystemExit(main(home/"tmp.sqlite",exercise))
    # 显卡驱动在 Qt 进程退出后才释放着色器缓存，由父进程回收隔离目录。
    (BASE/".scratch").mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=BASE/".scratch") as folder:
        args=[sys.executable,"-I","-B","-X","utf8","-u",str(Path(__file__).resolve()),"--worker"]
        result=subprocess.run(args,env=environment(Path(folder)),timeout=140)
        raise SystemExit(result.returncode)
