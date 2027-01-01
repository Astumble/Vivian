"""Private CPU processes. Never attach to, expose or modify the user's API service."""

from contextlib import nullcontext
import json
import mmap
import os
from pathlib import Path
import queue
import subprocess
import threading
import time
import wave
from uuid import uuid4
from .audio import read_wav
from . import voice_probe

GSV = Path(r"D:\Tools\GPT-SoVITS")
PYTHON = GSV / "runtime/python.exe"


class Worker:
    def __init__(self, area):
        self.area = area
        self.proc = None
        self.lock = threading.Lock()
        self.guard = threading.Lock()
        self.closed = False
        self.last_cancel = {}

    def start(self):
        self.area.mkdir(exist_ok=True, parents=True)
        env = {
            k: v
            for k, v in os.environ.items()
            if k.upper()
            in {
                "SYSTEMROOT",
                "WINDIR",
                "SYSTEMDRIVE",
                "COMSPEC",
                "PATHEXT",
                "NUMBER_OF_PROCESSORS",
                "PROCESSOR_ARCHITECTURE",
                "USERPROFILE",
                "LOCALAPPDATA",
                "APPDATA",
                "PROGRAMDATA",
            }
        }
        env.update(
            HF_HUB_OFFLINE="1",
            TRANSFORMERS_OFFLINE="1",
            GRADIO_ANALYTICS_ENABLED="False",
            HF_HUB_DISABLE_TELEMETRY="1",
            OMP_NUM_THREADS="3",
            MKL_NUM_THREADS="3",
            CUDA_VISIBLE_DEVICES="",
            NLTK_DATA=str(GSV / "runtime/nltk_data"),
            TEMP=str(self.area),
            TMP=str(self.area),
            language="zh_CN",
            OPENBLAS_NUM_THREADS="1",
            MPLCONFIGDIR=str(self.area / "mpl"),
            NUMBA_CACHE_DIR=str(self.area / "numba"),
            PATH=os.pathsep.join(
                map(str, (GSV, GSV / "runtime", Path(os.environ["SYSTEMROOT"]) / "System32"))
            ),
        )
        pipe = subprocess.Popen(
            [
                str(PYTHON),
                "-I",
                "-B",
                "-u",
                "-X",
                "utf8",
                str(Path(__file__).with_name("model_worker.py")),
                str(self.area),
            ],
            cwd=GSV,
            env=env,
            creationflags=subprocess.CREATE_NO_WINDOW,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
        )
        messages = queue.Queue()

        def drain():
            try:
                for line in pipe.stdout:
                    if line.startswith(b"VIVIAN_RPC "):
                        messages.put(json.loads(line[11:]))
            finally:
                messages.put(None)

        threading.Thread(target=drain, daemon=True).start()
        self.proc, self.messages = pipe, messages

    def stop(self, close=False):
        with self.guard:
            self.closed |= close
            p, self.proc = self.proc, None
            if p:
                if p.poll() is None:
                    p.terminate()
                p.wait(5)
                p.stdin.close()
                p.stdout.close()

    def call(self, payload, stop):
        # An individual cancelled prediction need not cold-start the next line.
        # Bytes 0 and 1 carry the stop request and inference phase. Windows
        # releases this per-request channel when both handles close.
        tag = "Local\\VivianTTS-" + uuid4().hex if payload.get("op") == "tts" else None
        with self.lock, mmap.mmap(-1, 2, tagname=tag) if tag else nullcontext() as signal:
            if tag:
                payload = dict(payload, cancel_channel=tag)
            observe = payload.get("op") in ("asr", "tts") and voice_probe.online()
            if observe:
                payload = dict(payload, observe=True)
            with self.guard:
                if self.closed or stop():
                    raise InterruptedError()
                if not self.proc or self.proc.poll() is not None:
                    self.start()
                p, messages = self.proc, self.messages
                p.stdin.write((json.dumps(payload) + "\n").encode())
                p.stdin.flush()
            def reply(timeout, publish):
                # Keep progress on the caller thread with its operation context. During
                # cancellation drain through the terminal reply, never just one pulse.
                until = time.monotonic() + timeout
                while True:
                    packet = messages.get(timeout=max(0, until - time.monotonic()))
                    if not packet or "pulse" not in packet:
                        return packet
                    if publish:
                        voice_probe.forward(packet["pulse"], p.pid)
                    if time.monotonic() >= until:
                        raise queue.Empty

            deadline = time.monotonic() + 240
            while not stop():
                try:
                    result = reply(0.05, observe)
                except queue.Empty:
                    if time.monotonic() > deadline:
                        self.stop()
                        raise TimeoutError("本地推理超时")
                    continue
                if not result:
                    raise RuntimeError("模型子进程退出，请检查本地运行库")
                if not result["ok"]:
                    raise RuntimeError(result["error"])
                if stop():
                    raise InterruptedError()
                return result["value"]
            if signal is not None:
                started = time.monotonic()
                phase = signal[1]
                signal[0] = 1
                try:
                    # Only one RPC is in flight. Consume its reply before unlocking,
                    # including a normal result that raced this cancellation.
                    if reply(5.0, False) is not None:
                        raise InterruptedError()
                except queue.Empty:
                    pass
                finally:
                    self.last_cancel = dict(
                        when=phase, end=signal[1], seconds=round(time.monotonic() - started, 3)
                    )
            self.stop()
            raise InterruptedError()


class LocalModels:
    def __init__(self, root):
        self.root = Path(root).resolve()
        self.recognizer = None
        self.tts, self.asr = Worker(self.root / "tts"), Worker(self.root / "asr")

    def prepare_tts(self, weights=None, stop=lambda: False, *, ref=None):
        """Load a selected local pair and prime the approved reference, without speaking."""
        if stop():
            raise InterruptedError()
        if ref is not None:
            rate, pcm = read_wav(ref["path"], 10)
            if len(pcm) < rate * 3 or ref["lang"] not in ("zh", "en", "ja"):
                raise ValueError("预热需要已审核的 3–10 秒参考音")
        return self.tts.call(dict(op="tts.ready", weights=weights, ref=ref), stop)

    def synthesize(self, text, ref, path, weights=None, *, lang="zh", seed=31, stop=lambda: False):
        rate, x = read_wav(ref["path"], 10)
        if len(x) < rate * 3:
            raise ValueError("参考声音需为 3–10 秒")
        if not Path(path).resolve().is_relative_to(self.root):
            raise PermissionError("输出越界")
        if lang!="zh":
            raise ValueError("产品朗读只支持中文")
        result = self.tts.call(
            dict(
                op="tts", text=text, ref=ref, path=str(path), weights=weights, lang=lang, seed=seed
            ),
            stop,
        )

        if ref["lang"]!="zh" and not stop():
            from .audio import trim_lead, write_wav
            sr, data = read_wav(path)
            trimmed = trim_lead(sr,data)
            if len(trimmed)<len(data):
                write_wav(path,sr,trimmed)
        return result

    def prepare_asr(self, lang="zh", stop=lambda: False):
        if lang not in ("zh", "en", "ja"):
            raise ValueError("请选择中文、英文或日文")
        result = self.asr.call(dict(op="asr.ready", lang=lang), stop)
        self.recognizer = result["model"]
        return self.recognizer

    def transcribe(self, path, lang="zh", stop=lambda: False, *, engine="auto"):
        if engine not in ("auto", "paraformer", "whisper") or (engine=="paraformer" and lang!="zh"):
            raise ValueError("识别模型与语种不匹配")
        if stop():
            raise InterruptedError()
        if lang not in ("zh", "en", "ja"):
            raise ValueError("请选择中文、英文或日文")
        try:
            read_wav(path)
        except (EOFError, wave.Error) as error:
            raise ValueError("请使用完整的 WAV 文件") from error
        result = self.asr.call(dict(op="asr", path=str(Path(path).resolve()), lang=lang, engine=engine), stop)
        self.recognizer = result["model"]
        return result["text"]

    def close(self):
        self.asr.stop(True)
        self.tts.stop(True)
