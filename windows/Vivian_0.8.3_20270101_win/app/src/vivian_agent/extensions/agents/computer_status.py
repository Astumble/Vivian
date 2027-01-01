"""Fixed, local, read-only workstation statistics. No shell or user-supplied paths."""
import ctypes
import os
from pathlib import Path
import shutil
import sys


class _Memory(ctypes.Structure):
    _fields_ = [("length", ctypes.c_uint32), ("load", ctypes.c_uint32)] + [
        (name, ctypes.c_uint64) for name in ("total", "available", "page", "free_page",
                                             "virtual", "free_virtual", "extended")]


def _memory() -> dict:
    info = _Memory()
    info.length = ctypes.sizeof(info)
    if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(info)):
        return {}
    return dict(ram_total_mib=info.total >> 20, ram_free_mib=info.available >> 20,
                ram_used_percent=info.load)


def overview(project: Path, op: str, args: dict) -> dict:
    if op != "overview" or args != {} or sys.platform != "win32":
        raise PermissionError("STATUS_SCOPE")
    version = sys.getwindowsversion()
    data = dict(ok=True, system="Windows", build=version.build, cpu_threads=os.cpu_count(),
                process_bits=ctypes.sizeof(ctypes.c_void_p) * 8)
    try:
        data.update(_memory())
    except OSError:
        pass
    try:
        if not str(project).startswith(("//", "\\\\")):
            usage = shutil.disk_usage(project)
            data.update(project_volume_mib=usage.total >> 20, project_free_mib=usage.free >> 20)
    except OSError:
        pass
    return data
