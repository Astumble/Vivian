"""Measure steady-state position-only window moves and foreground WebEngine frames on Windows."""
import argparse
import ctypes
from ctypes import wintypes
import json
import math
import os
from pathlib import Path
import runpy
import subprocess
import sys
import time

from desktop_samples import family, note_window

HERE = Path(__file__).resolve().parent
seed = runpy.run_path(str(HERE / "verify-desktop.py"))["seed"]
summary = runpy.run_path(str(HERE / "summarize-desktop-probe.py"))["summary"]
user = ctypes.windll.user32
OBSERVE = """
(() => {
  const id = new URLSearchParams(location.search).get("id");
  const ready = () => {
    if (document.getElementById("editor-id")?.textContent !== id) return;
    observer.disconnect();
    console.log("DRAG_EDITOR_READY");
    if (id !== SOURCE) return;
    let batch = [];
    function frame(t) {
      batch.push(performance.timeOrigin + t);
      if (batch.length === 12) {
        console.log("DRAG_TIMES " + JSON.stringify(batch));
        batch = [];
      }
      requestAnimationFrame(frame);
    }
    requestAnimationFrame(frame);
  };
  const observer = new MutationObserver(ready);
  observer.observe(document.getElementById("editor-id"), {subtree:true, childList:true});
  ready();
})();
"""


def wait_ready(process, workspace, ids, edges):
    runtime = workspace / "native_app/.runtime/pyside-shell.log"
    logs = workspace / ".m11-tmp"
    pending = set(ids)
    deadline = time.monotonic() + 100
    while process.poll() is None and time.monotonic() < deadline:
        for note in list(pending):
            log = logs / f"js-console-note-{note}.log"
            if log.is_file() and " DRAG_EDITOR_READY" in log.read_text(encoding="utf-8"):
                pending.remove(note)
        if not pending and runtime.read_text(encoding="utf-8").count("edge-window-created ") >= edges:
            hwnd = note_window(family(process.pid), ids[0][-4:])
            if hwnd:
                return hwnd
        time.sleep(.25)
    raise RuntimeError(f"Desktop readiness failed ({len(pending)} editors outstanding)")


def close_desktop(pid):
    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def visit(hwnd, _):
        owner = wintypes.DWORD()
        user.GetWindowThreadProcessId(wintypes.HWND(hwnd), ctypes.byref(owner))
        if owner.value == pid:
            title = ctypes.create_unicode_buffer(256)
            user.GetWindowTextW(wintypes.HWND(hwnd), title, 256)
            if title.value == "VivianAgent 工作台":
                user.PostMessageW(wintypes.HWND(hwnd), 0x0010, 0, 0)
        return True
    user.EnumWindows(visit, 0)


def measure(hwnd, seconds):
    calls = []
    start = time.perf_counter()
    begin = time.time_ns() / 1e6
    while time.perf_counter() - start < seconds:
        tick = time.perf_counter()
        phase = (tick - start) * 2 * math.pi / 2.4
        x, y = round(200 + 100 * math.sin(phase)), round(160 + 50 * math.cos(phase))
        # SWP_NOSIZE | SWP_NOZORDER | SWP_NOACTIVATE. No resize or forced repaint.
        if not user.SetWindowPos(hwnd, None, x, y, 0, 0, 0x15):
            raise ctypes.WinError()
        calls.append((time.perf_counter() - tick) * 1000)
        time.sleep(max(0, 1 / 60 - (time.perf_counter() - tick)))
    return begin, time.time_ns() / 1e6, calls


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--exe", required=True, type=Path)
    parser.add_argument("--windows", type=int, choices=[5, 20], required=True)
    parser.add_argument("--seconds", type=int, default=12)
    parser.add_argument("--compat", action="store_true")
    args = parser.parse_args()
    out = args.output.resolve()
    out.mkdir(parents=True, exist_ok=False)
    workspace = out / "workspace"
    edges = 5 if args.windows == 5 else 50
    service, ids = seed(workspace, args.windows, edges)
    service.patch_note(ids[0], {"visibility": "pinned"})
    script = out / "sample.js"
    script.write_text(OBSERVE.replace("SOURCE", json.dumps(ids[0])), encoding="utf-8")
    env = dict(os.environ, M11_PROBE_NOTE_IDS=",".join(ids), M11_PROBE_STAGGER_MS="110",
               M9_NOTE_JS_AFTER_LOAD=str(script), M9_AUTO_CLOSE_MS="180000")
    argv = [str(args.exe.resolve()), "--workspace", str(workspace), "--host-port", "9"]
    if args.compat:
        argv.append("--compat")
    process = subprocess.Popen(argv, env=env)
    try:
        hwnd = wait_ready(process, workspace, ids, edges)
        time.sleep(2)
        begin, end, calls = measure(hwnd, args.seconds)
        time.sleep(2)
    finally:
        close_desktop(process.pid)
        try:
            process.wait(timeout=15)
        except subprocess.TimeoutExpired:
            subprocess.run(["taskkill", "/PID", str(process.pid), "/T", "/F"], capture_output=True)
            raise
    log = workspace / f".m11-tmp/js-console-note-{ids[0]}.log"
    stamps = [t for line in log.read_text(encoding="utf-8").splitlines() if " DRAG_TIMES " in line
              for t in json.loads(line.split(" DRAG_TIMES ")[1]) if begin <= t <= end]
    frames = [b - a for a, b in zip(stamps, stamps[1:])]
    result = dict(windows=args.windows, edges=edges, seconds=args.seconds, exit=process.returncode,
                  compat=args.compat, dpi=user.GetDpiForSystem(), dispatch_ms=summary(calls),
                  web_frame_ms=summary(frames), web_intervals_ms=frames, dispatch_samples_ms=calls)
    (out / "result.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(result["dispatch_ms"], result["web_frame_ms"], flush=True)
    if not frames or process.returncode:
        sys.exit(1)


if __name__ == "__main__":
    main()
