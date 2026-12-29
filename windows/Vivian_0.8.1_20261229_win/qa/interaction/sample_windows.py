"""Two private native windows. No desktop capture, hooks, IPC sockets or global keystrokes."""

import json, os
import sys
import threading
import win32api as api
import win32con as c
import win32gui as w

instance = api.GetModuleHandle(None)
windows = []


def proc(hwnd, msg, wp, lp):
    if msg == c.WM_APP + 7 and hwnd in windows:
        w.SetActiveWindow(hwnd)
        w.SetFocus(w.GetDlgItem(hwnd, 11))
        return 1
    if msg == c.WM_COMMAND and wp & 65535 in (12, 13) and not (wp >> 16):
        w.SetWindowText(w.GetDlgItem(hwnd, 14), "已记录" if wp == 12 else "模拟提交完成")
        return 0
    if msg == c.WM_DESTROY and not any(w.IsWindow(h) for h in windows if h != hwnd):
        w.PostQuitMessage(0)
        return 0
    return w.DefWindowProc(hwnd, msg, wp, lp)


cls = w.WNDCLASS()
cls.hInstance = instance
cls.lpszClassName = "VivianIsolatedSample"
cls.lpfnWndProc = proc
cls.hbrBackground = c.COLOR_WINDOW + 1
atom = w.RegisterClass(cls)
for i in range(2):
    h = w.CreateWindow(
        atom,
        "独立练习窗口 " + str(i + 1),
        c.WS_OVERLAPPEDWINDOW,
        40 + 440 * i,
        100,
        430,
        300,
        0,
        0,
        instance,
        None,
    )
    windows.append(h)
    for j, (name, label, x, y, width, height, style) in enumerate(
        [
            ("Static", "练习区 · 只修改本窗口的内容", 16, 12, 366, 28, 0),
            ("Edit", "", 16, 47, 374, 92, c.ES_MULTILINE | c.ES_AUTOVSCROLL | c.WS_VSCROLL | c.WS_BORDER),
            ("Button", "记录", 16, 153, 110, 35, 0),
            ("Button", "模拟提交", 143, 153, 116, 35, 0),
            ("Static", "等待操作", 16, 207, 215, 33, 0),
            ("Edit", "", 261, 206, 129, 28, c.ES_PASSWORD | c.WS_BORDER),
        ]
    ):
        w.CreateWindow(
            name, label, c.WS_CHILD | c.WS_VISIBLE | style, x, y, width, height, h, 10 + j, instance, None
        )
    w.ShowWindow(h, c.SW_SHOWNOACTIVATE)
    # Do not announce readiness before the child controls' first full paint.
    w.RedrawWindow(h, None, None, c.RDW_INVALIDATE | c.RDW_UPDATENOW | c.RDW_ALLCHILDREN)
print(json.dumps([os.getpid(), os.getppid(), windows]), flush=True)


def close_on_exit():
    sys.stdin.buffer.read()
    for h in windows:
        if w.IsWindow(h):
            w.PostMessage(h, c.WM_CLOSE, 0, 0)


threading.Thread(target=close_on_exit, daemon=True).start()
w.PumpMessages()
