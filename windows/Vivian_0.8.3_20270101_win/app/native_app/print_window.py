"""
M11 阶段 0：用 Win32 PrintWindow 抓取"窗口自身"的合成画面（即使被前台窗口挡住）。

所属层：桌面外壳（native_app）。
上游调用者：windows.py（仅 M11_PRINTWINDOW=1 时）。
下游依赖：ctypes / GDI / QtGui.QImage。

为什么不用 QWidget.grab()：grab() 走 Qt backing store，会强制重绘，正好掩盖
"QWebEngine 首帧没提交到合成器"的白屏问题；PrintWindow(PW_RENDERFULLCONTENT)
读的是窗口当前合成内容，更接近用户在屏幕上看到的样子。
"""

from __future__ import annotations

import ctypes
import struct
from ctypes import wintypes
from pathlib import Path

from PySide6.QtGui import QImage

USER32 = ctypes.windll.user32
GDI32 = ctypes.windll.gdi32

PW_RENDERFULLCONTENT = 0x00000002


class BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [
        ("biSize", wintypes.DWORD),
        ("biWidth", wintypes.LONG),
        ("biHeight", wintypes.LONG),
        ("biPlanes", wintypes.WORD),
        ("biBitCount", wintypes.WORD),
        ("biCompression", wintypes.DWORD),
        ("biSizeImage", wintypes.DWORD),
        ("biXPelsPerMeter", wintypes.LONG),
        ("biYPelsPerMeter", wintypes.LONG),
        ("biClrUsed", wintypes.DWORD),
        ("biClrImportant", wintypes.DWORD),
    ]


# 64 位下必须声明句柄为指针大小，否则 HDC/HBITMAP 会被截断成 32 位（PrintWindow 静默失败）。
USER32.GetWindowDC.argtypes = [wintypes.HWND]
USER32.GetWindowDC.restype = wintypes.HDC
USER32.ReleaseDC.argtypes = [wintypes.HWND, wintypes.HDC]
USER32.ReleaseDC.restype = ctypes.c_int
USER32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
USER32.GetWindowRect.restype = wintypes.BOOL
USER32.PrintWindow.argtypes = [wintypes.HWND, wintypes.HDC, wintypes.UINT]
USER32.PrintWindow.restype = wintypes.BOOL
GDI32.CreateCompatibleDC.argtypes = [wintypes.HDC]
GDI32.CreateCompatibleDC.restype = wintypes.HDC
GDI32.CreateCompatibleBitmap.argtypes = [wintypes.HDC, ctypes.c_int, ctypes.c_int]
GDI32.CreateCompatibleBitmap.restype = wintypes.HBITMAP
GDI32.SelectObject.argtypes = [wintypes.HDC, wintypes.HGDIOBJ]
GDI32.SelectObject.restype = wintypes.HGDIOBJ
GDI32.GetDIBits.argtypes = [
    wintypes.HDC,
    wintypes.HBITMAP,
    wintypes.UINT,
    wintypes.UINT,
    ctypes.c_void_p,
    ctypes.POINTER(BITMAPINFOHEADER),
    wintypes.UINT,
]
GDI32.GetDIBits.restype = ctypes.c_int
GDI32.DeleteObject.argtypes = [wintypes.HGDIOBJ]
GDI32.DeleteObject.restype = wintypes.BOOL
GDI32.DeleteDC.argtypes = [wintypes.HDC]
GDI32.DeleteDC.restype = wintypes.BOOL


def capture_hwnd(hwnd: int, path: Path) -> tuple[bool, str]:
    """把 hwnd 的当前合成画面存成 PNG；返回 (是否成功, 失败原因)。"""
    rect = wintypes.RECT()
    if not USER32.GetWindowRect(wintypes.HWND(hwnd), ctypes.byref(rect)):
        return False, "GetWindowRect failed"
    width = rect.right - rect.left
    height = rect.bottom - rect.top
    if width <= 0 or height <= 0:
        return False, f"bad size {width}x{height}"
    window_dc = USER32.GetWindowDC(wintypes.HWND(hwnd))
    if not window_dc:
        return False, "GetWindowDC failed"
    memory_dc = GDI32.CreateCompatibleDC(window_dc)
    if not memory_dc:
        USER32.ReleaseDC(wintypes.HWND(hwnd), window_dc)
        return False, "CreateCompatibleDC failed"
    bitmap = GDI32.CreateCompatibleBitmap(window_dc, width, height)
    if not bitmap:
        GDI32.DeleteDC(memory_dc)
        USER32.ReleaseDC(wintypes.HWND(hwnd), window_dc)
        return False, "CreateCompatibleBitmap failed"
    GDI32.SelectObject(memory_dc, bitmap)
    try:
        # 先试 PW_RENDERFULLCONTENT（能抓 DirectComposition）；任务栏等 DWM 窗口会返回 0，
        # 再退回 flag=0（WM_PRINT 路径）作为兼容。
        printed = False
        for flags in (PW_RENDERFULLCONTENT, 0):
            if USER32.PrintWindow(wintypes.HWND(hwnd), memory_dc, flags):
                printed = True
                break
        if not printed:
            return False, "PrintWindow returned 0"
        return _save_bitmap(memory_dc, bitmap, width, height, path)
    finally:
        GDI32.DeleteObject(bitmap)
        GDI32.DeleteDC(memory_dc)
        USER32.ReleaseDC(wintypes.HWND(hwnd), window_dc)


def _save_bitmap(memory_dc, bitmap, width: int, height: int, path: Path) -> tuple[bool, str]:
    header = BITMAPINFOHEADER()
    header.biSize = ctypes.sizeof(BITMAPINFOHEADER)
    header.biWidth = width
    header.biHeight = -height  # 负值 = 自上而下
    header.biPlanes = 1
    header.biBitCount = 32
    header.biCompression = 0
    buffer = ctypes.create_string_buffer(width * height * 4)
    copied = GDI32.GetDIBits(
        memory_dc, bitmap, 0, height, ctypes.cast(buffer, ctypes.c_void_p),
        ctypes.byref(header), 0,
    )
    if copied == 0:
        return False, "GetDIBits copied 0"
    file_header = struct.pack("<2sIHHI", b"BM", 14 + 40 + len(buffer), 0, 0, 14 + 40)
    info_header = struct.pack(
        "<IiiHHIIiiII", 40, width, -height, 1, 32, 0, len(buffer), 0, 0, 0, 0
    )
    image = QImage.fromData(file_header + info_header + buffer.raw, "BMP")
    if image.isNull():
        return False, "QImage.fromData(BMP) null"
    path.parent.mkdir(parents=True, exist_ok=True)
    if not image.convertToFormat(QImage.Format.Format_RGB32).save(str(path), "PNG"):
        return False, "PNG save failed"
    return True, "ok"
