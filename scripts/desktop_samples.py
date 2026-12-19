"""Sample only the process and windows started by the disposable desktop probe."""
import csv
import ctypes
from ctypes import wintypes as w
import time


class Memory(ctypes.Structure):
    _fields_ = [("cb", w.DWORD), ("faults", w.DWORD)] + [
        (name, ctypes.c_size_t) for name in
        ("peak", "working", "pool_peak", "pool", "nonpaged_peak", "nonpaged", "pagefile", "pagefile_peak")
    ]


def process_stats(handle):
    memory = Memory()
    memory.cb = ctypes.sizeof(memory)
    if not ctypes.windll.psapi.GetProcessMemoryInfo(handle, ctypes.byref(memory), memory.cb):
        raise ctypes.WinError()
    times = [ctypes.c_ulonglong() for _ in range(4)]
    if not ctypes.windll.kernel32.GetProcessTimes(handle, *(ctypes.byref(t) for t in times)):
        raise ctypes.WinError()
    return memory.working, (times[2].value + times[3].value) / 10_000_000


def family(pid):
    class Entry(ctypes.Structure):
        _fields_ = [("size", w.DWORD), ("usage", w.DWORD), ("pid", w.DWORD),
                    ("heap", ctypes.c_size_t), ("module", w.DWORD), ("threads", w.DWORD),
                    ("parent", w.DWORD), ("priority", w.LONG), ("flags", w.DWORD),
                    ("executable", w.WCHAR * 260)]
    kernel = ctypes.windll.kernel32
    kernel.CreateToolhelp32Snapshot.restype = w.HANDLE
    handle = w.HANDLE(kernel.CreateToolhelp32Snapshot(2, 0))
    entry = Entry()
    entry.size = ctypes.sizeof(entry)
    parents = {}
    try:
        valid = kernel.Process32FirstW(handle, ctypes.byref(entry))
        while valid:
            parents[entry.pid] = entry.parent
            valid = kernel.Process32NextW(handle, ctypes.byref(entry))
    finally:
        kernel.CloseHandle(handle)
    ids = {pid}
    while True:
        children = {key for key, parent in parents.items() if parent in ids}
        if children <= ids:
            return ids
        ids.update(children)


def stats(ids):
    memory = cpu = 0
    kernel = ctypes.windll.kernel32
    kernel.OpenProcess.restype = w.HANDLE
    for pid in ids:
        handle = w.HANDLE(kernel.OpenProcess(0x410, False, pid))
        if handle:
            try:
                working, seconds = process_stats(handle)
                memory += working
                cpu += seconds
            finally:
                kernel.CloseHandle(handle)
    return memory, cpu


def note_window(pids, suffix):
    matches = []
    user = ctypes.windll.user32
    @ctypes.WINFUNCTYPE(w.BOOL, w.HWND, w.LPARAM)
    def visit(hwnd, data):
        owner = w.DWORD()
        user.GetWindowThreadProcessId(w.HWND(hwnd), ctypes.byref(owner))
        if owner.value in pids and user.IsWindowVisible(w.HWND(hwnd)):
            title = ctypes.create_unicode_buffer(256)
            user.GetWindowTextW(w.HWND(hwnd), title, 256)
            if title.value.endswith(" · " + suffix):
                matches.append(hwnd)
        return True
    user.EnumWindows(visit, 0)
    return w.HWND(matches[0]) if matches else None


def monitor(process, out, ids, duration, exercise):
    start = time.perf_counter()
    sample_at = move_at = close_at = 0
    step = 0
    with ((out / "resources.csv").open("w", newline="") as file,
          (out / "geometry-dispatch.csv").open("w", newline="") as geometry_file):
        rows = csv.writer(file)
        geometry = csv.writer(geometry_file)
        rows.writerow(["elapsed_s", "process_tree_working_set_bytes", "process_tree_cpu_s", "processes"])
        geometry.writerow(["elapsed_s", "move_window_ms"])
        while process.poll() is None:
            elapsed = time.perf_counter() - start
            if elapsed > duration + 90:
                raise TimeoutError("Desktop did not exit")
            if elapsed >= sample_at:
                pids = family(process.pid)
                rows.writerow([round(elapsed, 3), *stats(pids), len(pids)])
                file.flush()
                sample_at = elapsed + 1
            if exercise and 6 < elapsed < duration - 4 and elapsed >= move_at:
                hwnd = note_window(pids, ids[0][-4:])
                if hwnd:
                    offset = step % 70
                    moved_at = time.perf_counter()
                    ctypes.windll.user32.MoveWindow(hwnd, 80 + offset, 100, 460 + offset, 380, True)
                    geometry.writerow([round(elapsed, 3), round((time.perf_counter() - moved_at)*1000, 3)])
                    step += 1
                move_at = elapsed + (0.016 if duration < 120 else 0.25)
            if exercise and duration > 120 and 30 < elapsed < duration - 20 and elapsed >= close_at:
                hwnd = note_window(pids, ids[-1][-4:])
                if hwnd:
                    ctypes.windll.user32.PostMessageW(hwnd, 0x0010, 0, 0)
                close_at = elapsed + 60
            time.sleep(0.01 if exercise and duration < 120 else 0.15)
