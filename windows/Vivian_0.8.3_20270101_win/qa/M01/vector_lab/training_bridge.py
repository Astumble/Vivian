"""One local CPU process. Corpus and results travel only over pipes."""
import json
import math
import os
from pathlib import Path
import subprocess
import threading

from PySide6.QtCore import QObject, Signal, Slot
from vivian_agent.application.memory_policy import classify

from .telemetry import normalize
from .lab_paths import TRAINING_ROOT

HERE = Path(__file__).resolve().parent


class TrainingBridge(QObject):
    event = Signal(str)

    def __init__(self, view, work=None):
        super().__init__(view)
        self.proc = None
        self.serial = 0
        self.reader = None
        self.ready = False

    def emit(self, serial: int, **fields) -> None:
        if serial == self.serial:
            self.event.emit(json.dumps(dict(epoch=serial, **fields), ensure_ascii=False, allow_nan=False,
                                       separators=(",", ":")))

    def stop(self) -> None:
        self.serial += 1
        self.ready = False
        proc, self.proc = self.proc, None
        if proc is None:
            return
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=2)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()
        if self.reader:
            self.reader.join()
            self.reader = None
        proc.stdin.close()
        proc.stdout.close()

    def close(self) -> None:
        self.stop()

    @Slot(str)
    def command(self, name: str) -> None:
        if name == "stop":
            self.stop()
            self.emit(self.serial, status="已停止", mode="stopped", reset=True)
        else:
            self.emit(self.serial, error="请先输入本轮训练语料。")

    @Slot(str)
    def train(self, corpus: str) -> None:
        corpus = corpus.strip()
        if not 3 <= len(corpus) <= 400 or len(set(corpus)) < 2 or classify(corpus) != 1:
            self.emit(self.serial, error="请输入 3 至 400 字的普通合成语料，至少包含两种字符。")
            return
        python = TRAINING_ROOT / ".venv/Scripts/python.exe"
        if not python.is_file():
            self.emit(self.serial, status="训练环境缺失", error="未找到本机 CPU 工程的 PyTorch 环境。")
            return
        self.stop()
        self.emit(self.serial, status="启动 PyTorch…", mode="running", source="本机 CPU 训练", reset=True)
        env = {k: os.environ[k] for k in ("SystemRoot", "WINDIR", "PATH", "COMSPEC", "NUMBER_OF_PROCESSORS",
                                           "PROCESSOR_ARCHITECTURE", "TEMP", "TMP") if k in os.environ}
        env.update(OMP_NUM_THREADS="2", MKL_NUM_THREADS="2", HOME=str(HERE), USERPROFILE=str(HERE))
        try:
            self.proc = subprocess.Popen(
                [str(python), "-I", "-B", "-X", "utf8", "-u", str(HERE/"tiny_train.py")],
                cwd=HERE, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL, encoding="utf-8", errors="replace",
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            self._send(dict(corpus=corpus))
        except OSError:
            self.stop()
            self.emit(self.serial, status="启动失败", mode="stopped", error="无法启动 CPU 训练进程。")
            return
        self.reader = threading.Thread(target=self._stream, args=(self.serial, self.proc), daemon=True)
        self.reader.start()

    def _send(self, obj):
        self.proc.stdin.write(json.dumps(obj, ensure_ascii=False, allow_nan=False) + "\n")
        self.proc.stdin.flush()

    def _stream(self, serial, proc):
        try:
            for line in proc.stdout:
                if serial != self.serial:
                    return
                if not line.startswith("{"):
                    continue
                obj = json.loads(line)
                if "ready" in obj:
                    self.ready = True
                    self.emit(serial, mode="ready", status="模型就绪")
                elif "error" in obj:
                    self.emit(serial, error=obj["error"])
                else:
                    frame = normalize(obj)
                    self.emit(serial, frame=frame, status="续写中" if frame["text"] else "训练中")
        except Exception:
            if proc.poll() is None:
                proc.terminate()
        if serial == self.serial:
            self.ready = False
            self.emit(serial, status="已停止", mode="stopped", error="本次训练进程已退出。", reset=True)

    @Slot(str, float)
    def generate(self, prompt: str, temperature: float) -> None:
        if not self.ready or not self.proc or self.proc.poll() is not None:
            return
        if not prompt.strip() or len(prompt) > 64 or classify(prompt) != 1 or not math.isfinite(temperature):
            self.emit(self.serial, error="请输入训练词表内的普通合成文本，最多 64 字。")
            return
        try:
            self.ready = False
            self.emit(self.serial, mode="generating", status="续写中")
            self._send(dict(prompt=prompt, temperature=temperature))
        except OSError:
            self.stop()
            self.emit(self.serial, mode="stopped", error="模型进程已退出。", reset=True)

