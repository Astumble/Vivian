"""Keep training and file decoding off the Qt UI thread. One owned CPU process at a time."""
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import subprocess
import threading

from PySide6.QtCore import QObject, Signal, Slot, QTimer
from PySide6.QtWidgets import QFileDialog

from .telemetry import TraceReader, normalize

HERE = Path(__file__).resolve().parent
TRAINING_ROOT = HERE.parents[4] / "Simulation_Training_LLM_of_CPU"


class TrainingBridge(QObject):
    event = Signal(str)

    def __init__(self, view, work):
        super().__init__(view)
        self.work = work
        self.view = view
        self.reader = None
        self.proc = None
        self.serial = 0
        self.pool = ThreadPoolExecutor(1)
        self.follow = QTimer(self)
        self.follow.timeout.connect(self.poll)
        self.loading = False

    def emit(self, serial, **kv):
        if serial == self.serial:
            self.event.emit(json.dumps(dict(epoch=serial, **kv), ensure_ascii=False, allow_nan=False,
                                       separators=(",", ":")))

    def stop(self):
        self.serial += 1
        self.follow.stop()
        self.reader = None
        self.loading = False
        proc,self.proc = self.proc,None
        if proc is not None and proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=2)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()

    def close(self):
        self.stop()
        self.pool.shutdown(wait=True, cancel_futures=True)

    @Slot(str)
    def command(self, name):
        if name == "stop":
            self.stop()
            self.emit(self.serial,status="已停止",mode="stopped")
        elif name in ("demo","file"):
            path = HERE / "example.jsonl"
            if name == "file":
                filename,_ = QFileDialog.getOpenFileName(self.view,"选择注意力快照或训练记录",
                    str(TRAINING_ROOT if TRAINING_ROOT.exists() else HERE),
                    "训练快照 (*.jsonl *.json)")
                if not filename:
                    return
                path = Path(filename)
            self.open_trace(path, name=="file")
        elif name == "train":
            self.train()

    def open_trace(self, path, watch=True):
        self.stop()
        self.reader = TraceReader(path)
        self.emit(self.serial,status="读取记录…",mode="watch" if watch else "demo",
                  source=path.name if watch else "本地训练回放",reset=True)
        self.poll()
        if watch:
            self.follow.start(650)

    def poll(self):
        if self.reader is not None and not self.loading:
            self.loading = True
            self.pool.submit(self._load,self.serial,self.reader)

    def _load(self,serial,reader):
        try:
            old = reader.epoch
            frames = reader.read()
            for i,frame in enumerate(frames):
                if serial != self.serial:
                    return
                self.emit(serial,frame=frame,batch=i<len(frames)-1,replace=i==0 and old!=reader.epoch,
                          status="已采集" if i==len(frames)-1 else "载入中")
        except (ValueError,KeyError,TypeError,IndexError,OverflowError,OSError) as exc:
            reason=str(exc) if type(exc) is ValueError else "请核对快照格式、权限及写入状态"
            self.emit(serial,status="无法读取",error=reason[:130])
        finally:
            if serial==self.serial:
                self.loading=False

    def train(self):
        python = TRAINING_ROOT / ".venv/Scripts/python.exe"
        if not python.is_file():
            self.emit(self.serial,status="训练环境缺失",error="请使用原 CPU 工程的 PyTorch 环境，或导入已有记录。")
            return
        self.stop()
        self.emit(self.serial,status="启动 PyTorch…",mode="running",source="本机 CPU 训练",reset=True)
        env={k:os.environ[k] for k in ("SystemRoot","WINDIR","PATH","COMSPEC","NUMBER_OF_PROCESSORS",
                                       "PROCESSOR_ARCHITECTURE","TEMP","TMP","APPDATA","LOCALAPPDATA") if k in os.environ}
        env.update(OMP_NUM_THREADS="2",MKL_NUM_THREADS="2",HOME=str(self.work),USERPROFILE=str(self.work))
        try:
            proc=subprocess.Popen([str(python),"-I","-B","-X","utf8","-u",str(HERE/"tiny_train.py")],
                    cwd=self.work,env=env,stdin=subprocess.PIPE,stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,encoding="utf-8",errors="replace",
                    creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
        except OSError:
            self.emit(self.serial,status="启动失败",mode="stopped",error="无法启动 CPU 训练进程")
            return
        self.proc=proc
        threading.Thread(target=self._stream,args=(self.serial,proc),daemon=True).start()

    def _stream(self,serial,proc):
        reason="进程已退出"
        try:
            for line in proc.stdout:
                if serial!=self.serial:
                    return
                if not line.startswith("{"):
                    reason=line.strip()[:120]
                    continue
                obj=json.loads(line)
                if "ready" in obj:
                    self.emit(serial,mode="ready",status="模型就绪")
                elif "error" in obj:
                    self.emit(serial,error=obj["error"])
                else:
                    f=normalize(obj)
                    self.emit(serial,frame=f,status="续写中" if f["text"] else "训练中")
        except Exception as exc:
            reason=str(exc)[:100]
            if proc.poll() is None:
                proc.terminate()
        self.emit(serial,status="已停止",mode="stopped",error=reason)

    @Slot(str,float)
    def generate(self,prompt,temperature):
        if self.proc and self.proc.poll() is None:
            try:
                self.proc.stdin.write(json.dumps(dict(prompt=prompt[:64],temperature=temperature))+"\n")
                self.proc.stdin.flush()
                self.emit(self.serial,mode="generating",status="续写中")
            except OSError:
                self.emit(self.serial,mode="stopped",error="模型进程已退出")
