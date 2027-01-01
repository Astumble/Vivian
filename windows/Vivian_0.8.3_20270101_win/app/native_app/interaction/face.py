"""One private process per opt-in. Only a calibrated, recent observation is usable."""

import json
import os
from pathlib import Path
import subprocess
from threading import Thread
import time
from collections import deque
from .capture import CaptureProgress, DeviceBusy, lease
from . import affect

STAGES = (
    "", "启动面捕进程", "导入 OpenCV", "导入 MediaPipe", "校验面捕模型", "加载面捕模型",
    "核对设备", "打开摄像头", "设置宽度", "设置高度", "设置帧率", "读取首帧",
    "转换首帧", "首帧推理", "交付首帧", "持续采集",
)

FAILURES = {
    1: "摄像头已变更，请重新选择",
    2: "摄像头正被另一个 Vivian 窗口使用",
    3: "摄像头访问被拒绝，请检查系统权限",
    4: "摄像头打开失败，请检查权限、设备占用和连接",
    6: "摄像头未返回首帧，请检查连接后手动重试",
    7: "面捕信号中断，已停用，请检查设备后重新开启",
    11: "本机面捕环境或模型不可用，请检查面捕依赖和模型文件",
    12: "面捕进程未正常关闭，请检查设备占用",
    13: "面捕进程异常，请重新开启",
}

ROOT = Path(__file__).resolve().parents[3]
PY = ROOT / ".scratch/interaction/face-runtime/Scripts/python.exe"
WORKER = Path(__file__).with_name("face_worker.py")


def launch(arg: str):
    if not PY.is_file():
        raise ValueError("未安装本版面捕环境，请按 README 复建")
    cache = ROOT / ".scratch/interaction/face-cache"
    cache.mkdir(parents=True, exist_ok=True)
    env = {
        k: v
        for k, v in os.environ.items()
        if k.upper() in ("SYSTEMROOT", "WINDIR", "SYSTEMDRIVE", "PATH", "PROGRAMDATA")
    }
    env.update(TEMP=str(cache), TMP=str(cache), MPLCONFIGDIR=str(cache), OMP_NUM_THREADS="1")
    return subprocess.Popen(
        [str(PY), "-I", "-B", "-X", "utf8", str(WORKER), arg],
        cwd=cache,
        env=env,
        creationflags=subprocess.CREATE_NO_WINDOW,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        text=True,
        encoding="utf8",
    )


class Camera:
    def __init__(self, controls):
        self.controls = controls
        self.proc = None
        self.available = []
        self.expression = None
        self.last = {}
        self.ticks = deque(maxlen=30)
        self.lips = 0
        self.message = ""
        self.reason = 0
        self.progress = None
        self.steps = self.stage_ms = self.dropped = 0
        self.stage_start = 0.
        self.greet = self.remote = False
        self.note = ""

    def devices(self) -> dict:
        self.available = []
        with launch("list") as proc:
            try:
                data, _ = proc.communicate(timeout=12)
            except subprocess.TimeoutExpired:
                proc.kill()
                raise ValueError("摄像头枚举超时")
        if proc.returncode:
            raise ValueError("无法列出摄像头，请检查本机面捕环境")
        self.available = json.loads(data)
        return dict(devices=[dict(id=d["id"], name=d["name"]) for d in self.available])

    def start(
        self, epoch: str, device: int, confirm: bool, greet: bool, remote: bool, note: str
    ) -> None:
        chosen = next((r for r in self.available if r["id"] == device), None)
        if (
            self.proc
            or self.controls.s.cancelled.is_set()
            or self.controls.epoch != epoch
            or confirm is not True
            or type(device) is not int
            or not chosen
            or type(greet) is not bool
            or type(remote) is not bool
            or not isinstance(note, str)
            or remote
            and not note
        ):
            raise PermissionError("请重新选择普通摄像头并确认本次授权")
        self.available = []
        self.steps = self.stage_ms = self.dropped = 0
        self.progress = CaptureProgress(3)
        self.guard = lease("camera")
        try:
            self.guard.__enter__()
            try:
                self.proc = launch(json.dumps(chosen))
            except Exception:
                self.guard.__exit__(None, None, None)
                raise
        except Exception as exc:
            self.reason = 2 if isinstance(exc, DeviceBusy) else 11
            self.message = FAILURES[self.reason]
            self.progress.finish(self.reason)
            raise ValueError(self.message) from exc
        self.expression = affect.Source(4)
        self.greet, self.remote, self.note = greet, remote, note
        self.reason = 0
        self.message = "面捕准备中"
        self.started = self.stage_start = time.monotonic()
        self.steps = 1
        self.ticks.clear()
        try:
            Thread(target=self._watch, args=(self.proc,), daemon=True).start()
        except RuntimeError:
            self.stop(13)
            raise

    def _watch(self, proc) -> None:
        failure = 0
        try:
            previous = ""
            for line in proc.stdout:
                row = json.loads(line)
                if "failure" in row:
                    failure = row["failure"] if row["failure"] in FAILURES else 13
                    break
                with self.controls.s.lock:
                    if proc is not self.proc:
                        break
                    if "stage" in row:
                        step = row["stage"]
                        if type(step) is int and self.steps < step < 15:
                            self.steps, self.stage_start = step, time.monotonic()
                        continue
                    age = time.perf_counter() - row["at"]
                    if not 0 <= age <= 0.6:
                        self.dropped += 1
                        if self.last:
                            self.last["measured"] = False
                        self.expression.put(None)
                        continue
                    now = time.monotonic()
                    if not self.last:
                        self.steps, self.stage_start = 15, now
                    row["at"] = now - age
                    cue = row.pop("expression", None)
                    measurement = None
                    if (row.get("hits") == 1 and row.get("dimension") == 52 and row.get("front")
                            and row["reliable"] and not row["multiple"] and .6 <= row.get("quality", 0) <= 1
                            and isinstance(cue, list) and len(cue) == 2
                            and all(type(x) in (float, int) for x in cue)):
                        signal = affect.Signal(cue[0], cue[1], .8 * row["quality"])
                        if signal.valid(4):
                            measurement = signal
                    self.expression.put(measurement, row["at"])
                    row["measured"] = measurement is not None
                    tag = row["event"]
                    if not row["reliable"]:
                        self.lips = 0
                    if row["talking"]:
                        self.lips = now
                    self.message = "面捕 · " + {
                        "front": "正面",
                        "smile": "微笑",
                        "turn": "转头",
                        "nod": "点头",
                        "away": "离席",
                        "back": "返回",
                    }.get(tag, "多人" if row["multiple"] else "暂不可判断")
                    self.ticks.append(now)
                    self.last = row
                    self.progress.frame(ms=row.get("ms"), hits=row.get("hits"),
                                        dimension=row.get("dimension"), score=row.get("score"))
                if tag != previous:
                    previous = tag
                    self.controls.observe(self, proc, tag)
        except (OSError, TypeError, KeyError, ValueError):
            failure = 13
        finally:
            with self.controls.s.lock:
                if proc is self.proc:
                    self.stop(failure or (7 if self.last else 6))
            proc.stdout.close()

    def snapshot(self) -> dict:
        last = self.last
        if (not self.proc or time.monotonic() - last.get("at", 0) > 0.75
                or self.expression and last.get("at", 0) < self.expression.window):
            return {}
        return last.copy()

    def check_timeout(self) -> None:
        if not self.proc or not hasattr(self, "started"):
            return
        with self.controls.s.lock:
            limit = 3 if self.last else 20
            if self.proc and time.monotonic() - self.last.get("at", self.started) > limit:
                self.stop(7 if self.last else 6)

    def status(self) -> dict:
        times = tuple(self.ticks)
        snapshot = self.snapshot()
        # A scene boundary invalidates the expression, not the transport.
        receiving = bool(self.proc and self.last and time.monotonic() - self.last["at"] <= .75)
        reliable = bool(snapshot.get("measured"))
        fps = (
            (len(times) - 1) / max(0.001, times[-1] - times[0])
            if len(times) > 1 and receiving
            else 0
        )
        stale = self.proc and self.last and not receiving
        elapsed = round((time.monotonic() - self.stage_start)*1000) if self.proc else self.stage_ms
        message = "面捕信号中断" if stale else self.message
        if receiving and not reliable:
            message = "摄像头已连接 · 未采到可靠正面人脸"
        if self.proc and not self.last:
            message = f"面捕 · {STAGES[self.steps]} · {elapsed/1000:.1f} 秒"
        return dict(
            steps=self.steps, stage_ms=elapsed, dropped=self.dropped,
            active=bool(self.proc), receiving=receiving, reliable=reliable, reason=self.reason,
            frames=self.progress.count if self.progress else 0,
            message=message, fps=round(fps, 1)
        )

    def stop(self, reason: int = 0) -> None:
        with self.controls.s.lock:
            proc, self.proc = self.proc, None
            if self.expression:
                self.expression.close()
                self.expression = None
            if proc:
                self.stage_ms = round((time.monotonic() - self.stage_start)*1000)
            self.greet = self.remote = False
            self.controls.message = ""
            self.last, self.note, self.lips = {}, "", 0
            if proc:
                try:
                    if proc.poll() is None:
                        try:
                            proc.stdin.write("stop\n")
                            proc.stdin.flush()
                            proc.wait(0.65)
                        except (OSError, subprocess.TimeoutExpired):
                            proc.kill()
                            proc.wait(0.5)
                except (OSError, subprocess.TimeoutExpired):
                    reason = 12
                finally:
                    try:
                        proc.stdin.close()
                    except OSError:
                        pass  # Broken pipe on worker exit.
                    self.guard.__exit__(None, None, None)
                    self.progress.finish(reason, steps=self.steps, ms=self.stage_ms)
            self.reason = reason
            self.message = FAILURES.get(reason, "")
            if reason and self.steps:
                self.message += f" · {STAGES[self.steps]} {self.stage_ms/1000:.1f} 秒"
            elif not reason:
                self.steps = self.stage_ms = self.dropped = 0
            stage = self.controls.s.host.plugins.room.stage
            if stage:
                stage.attend("face", "")
