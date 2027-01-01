"""
M10 启动器：单次启动（记忆上次可用模式），失败才回退一次，每次最多等 20s。

所属层：桌面外壳（native_app）。
上游调用者：用户双击 run.cmd / python -m native_app.launch。
下游依赖：main.py 子进程、QtWebEngine 环境变量。

为什么改成"记忆模式 + 单次启动"（M10 阶段 4）：
  旧实现固定 "默认参数等 30s → 杀进程 → 回退参数再等 45s"，最坏 76s；
  而本机一旦证明默认参数不可用，后续每次都要白白浪费 30s。
  现在把上次成功的模式写 native_app/.runtime/last-mode.json：
  下次冷启动直接走可用模式，一般 3–6 秒就能看到主窗口（ready marker 已提前到"窗口可见"）。

硬规则：
- --no-sandbox 只允许出现在回退分支；
- 回退必须写 native_app/.runtime/qt-launch.log 说明；
- 默认失败判据 = 子进程在 20s 内没有写出 ready marker（不是只看退出码）。
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path

WORKSPACE = Path(__file__).resolve().parents[1]
RUNTIME = WORKSPACE / "native_app" / ".runtime"
RUNTIME.mkdir(parents=True, exist_ok=True)
LOG = RUNTIME / "qt-launch.log"
SILENT_LOG = WORKSPACE / ".m11-tmp" / "launcher.log"
READY = WORKSPACE / ".m9-tmp" / "qt-shell-ready"
PAGE_READY = WORKSPACE / ".m9-tmp" / "qt-page-ready"
MODE_FILE = RUNTIME / "last-mode.json"
FALLBACK_FLAGS = (
    "--no-sandbox --disable-gpu --single-process --disable-gpu-sandbox "
    "--no-zygote --disable-dev-shm-usage"
)
ATTEMPT_TIMEOUT_S = 20.0
PAGE_TIMEOUT_S = 20.0


def log(message: str) -> None:
    """写启动日志（UTF-8 追加）：qt-launch.log 保留原格式，.m11-tmp/launcher.log 供 pythonw 静默排障。"""
    line = time.strftime("%Y-%m-%dT%H:%M:%S") + " " + message
    for path in (LOG, SILENT_LOG):
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("a", encoding="utf-8") as handle:
                handle.write(line + "\n")
        except OSError:
            pass
    # pythonw 下没有 stdout：只在有控制台时回声，避免静默启动因 print 失败。
    if sys.stdout is not None:
        print(line, flush=True)


def read_mode() -> str:
    """读取上次成功的启动模式；没有/坏文件按 default 处理。"""
    try:
        data = json.loads(MODE_FILE.read_text(encoding="utf-8"))
        mode = str(data.get("mode") or "")
        return mode if mode in ("default", "fallback") else "default"
    except (OSError, ValueError):
        return "default"


def write_mode(mode: str) -> None:
    """记录本次成功的启动模式（下次冷启动直接用），失败只记日志。"""
    try:
        temp = MODE_FILE.with_suffix(".tmp")
        temp.write_text(json.dumps({"mode": mode, "updatedAt": time.strftime("%Y-%m-%dT%H:%M:%S")}) + "\n", encoding="utf-8")
        os.replace(temp, MODE_FILE)
    except OSError as error:
        log(f"write mode failed: {error}")


def start_child(fallback: bool) -> subprocess.Popen:
    """启动 main.py 子进程；fallback=True 时注入一次禁沙箱/单进程参数。"""
    env = dict(os.environ)
    env["M9_QT_READY_PATH"] = str(READY)
    if fallback:
        env["M9_QT_FALLBACK"] = "1"
        env["QTWEBENGINE_CHROMIUM_FLAGS"] = FALLBACK_FLAGS
        env["QTWEBENGINE_DISABLE_SANDBOX"] = "1"
    else:
        env.pop("M9_QT_FALLBACK", None)
        env.pop("QTWEBENGINE_CHROMIUM_FLAGS", None)
        env.pop("QTWEBENGINE_DISABLE_SANDBOX", None)
    out = (RUNTIME / ("child-fallback.out.log" if fallback else "child-default.out.log")).open("a", encoding="utf-8")
    err = (RUNTIME / ("child-fallback.err.log" if fallback else "child-default.err.log")).open("a", encoding="utf-8")
    return subprocess.Popen(
        [sys.executable, str(Path(__file__).with_name("main.py"))],
        cwd=str(WORKSPACE),
        env=env,
        stdout=out,
        stderr=err,
        creationflags=getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0) if os.name == "nt" else 0,
    )


def kill_tree(process: subprocess.Popen) -> None:
    """结束子进程树，避免失败尝试留下悬挂的 Qt 进程。"""
    if process.poll() is not None:
        return
    if os.name == "nt":
        subprocess.run(["taskkill", "/PID", str(process.pid), "/T", "/F"], capture_output=True, check=False)
    else:
        process.terminate()


def wait_ready(process: subprocess.Popen, timeout_s: float) -> bool:
    """等待子进程写出 ready marker（主窗口可见）。"""
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        if READY.is_file():
            return True
        if process.poll() is not None:
            return False
        time.sleep(0.15)
    return False


def attempt(mode: str) -> dict | None:
    """
    按指定模式启动一次，返回 {mode, visible_ms, total_ms} 或 None。

    判据分两段（阶段 4）：
      1) visible marker：主窗口可见（这是 ≤8s 的验收指标）；
      2) page marker：页面真的加载完（证明 QtWebEngine 引擎能用）。
    只看 1) 会把"窗口闪一下但引擎 FATAL"误判成成功，所以模式选择必须等 2)。
    """
    READY.unlink(missing_ok=True)
    PAGE_READY.unlink(missing_ok=True)
    fallback = mode == "fallback"
    log(f"{mode} qt started")
    started = time.monotonic()
    child = start_child(fallback=fallback)
    if not wait_ready(child, ATTEMPT_TIMEOUT_S):
        log(f"{mode} qt failed (no visible marker in {ATTEMPT_TIMEOUT_S:.0f}s)")
        kill_tree(child)
        time.sleep(0.5)
        return None
    visible_ms = int((time.monotonic() - started) * 1000)
    log(f"{mode} qt visible in {visible_ms} ms")
    page_deadline = time.monotonic() + PAGE_TIMEOUT_S
    while time.monotonic() < page_deadline:
        if PAGE_READY.is_file():
            total_ms = int((time.monotonic() - started) * 1000)
            log(f"{mode} qt page loaded in {total_ms} ms")
            return {"mode": mode, "visible_ms": visible_ms, "total_ms": total_ms}
        if child.poll() is not None:
            break
        time.sleep(0.1)
    log(f"{mode} qt failed (page not loaded within {PAGE_TIMEOUT_S:.0f}s or child exited)")
    kill_tree(child)
    time.sleep(0.5)
    return None


def main() -> int:
    """冷启动：先试上次成功的模式，失败才回退一次；两者都失败返回 1。"""
    started = time.monotonic()
    mode = read_mode()
    log(f"launcher start mode={mode}")
    result = attempt(mode)
    if result is None:
        other = "fallback" if mode == "default" else "default"
        log(f"retrying once with {other} (<= {ATTEMPT_TIMEOUT_S:.0f}s visible / {PAGE_TIMEOUT_S:.0f}s page)")
        result = attempt(other)
        if result is None:
            log("both start modes failed; no window created")
            return 1
    write_mode(result["mode"])
    page_wait_ms = result["total_ms"] - result["visible_ms"]
    visible_from_entry = int((time.monotonic() - started) * 1000) - page_wait_ms
    log(
        f"launcher visible in {visible_from_entry} ms total in {int((time.monotonic() - started) * 1000)} ms "
        f"mode={result['mode']}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
