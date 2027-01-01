"""Operate only selected native controls. No input injection into the global desktop."""

from __future__ import annotations
import base64
import ctypes as c
from ctypes import wintypes as wt
import os
from pathlib import Path
import re
import subprocess
import time
import win32api
import win32con as con
import win32gui as gui
import win32process as proc

SENSITIVE = re.compile(
    r"登录|密码|口令|支付|银行|聊天|验证码|凭据|安全中心|隐私|授权|审批|"
    r"password|log.?in|sign.?in|private|credential|authenticat|wallet|incognito|"
    r"vivian|codex|任务管理器|注册表|控制面板|系统设置",
    re.I,
)
BLOCK = {
    "explorer",
    "cmd",
    "powershell",
    "pwsh",
    "windowsterminal",
    "conhost",
    "consent",
    "taskmgr",
    "regedit",
    "mmc",
    "wechat",
    "weixin",
    "qq",
    "telegram",
    "slack",
    "teams",
    "discord",
    "outlook",
    "chrome",
    "msedge",
    "firefox",
    "brave",
    "keepass",
    "1password",
    "bitwarden",
    "code",
    "devenv",
    "applicationframehost",
    "systemsettings",
    "wt",
    "wscript",
    "cscript",
    "mstsc",
    "winlogon",
}
ALLOWED = {"Edit", "Button", "Static", "ListBox", "ScrollBar", "RichEdit20W", "RICHEDIT50W", "RichEditD2DPT"}
KEYS = {"left": 37, "right": 39, "up": 38, "down": 40, "home": 36, "end": 35, "backspace": 8, "enter": 13}
HIGH = re.compile(
    r"提交|确认|上传|发送|分享|删除|移除|购买|付款|清空|安装|保存|发布|允许|授权|"
    r"send|delete|submit|save|publish|allow|install|remove|confirm|apply|ok\b",
    re.I,
)


def message(h, msg, w=0, lparam=0):
    result = c.c_size_t()
    if not c.windll.user32.SendMessageTimeoutW(
        wt.HWND(h), msg, c.c_size_t(w), c.c_ssize_t(lparam), 2 | 32, 250, c.byref(result)
    ):
        raise PermissionError("目标没有响应，已停止")
    return result.value


def label(h):
    buf = c.create_unicode_buffer(257)
    message(h, con.WM_GETTEXT, len(buf), c.addressof(buf))
    return buf.value


def process(h):
    tid, pid = proc.GetWindowThreadProcessId(h)
    if pid == os.getpid() or not gui.IsWindowVisible(h) or gui.GetAncestor(h, 2) != h:
        raise PermissionError("不能选择宿主、子窗口或不可见窗口")
    p = win32api.OpenProcess(0x1000, False, pid)
    try:
        buf = c.create_unicode_buffer(2048)
        size = wt.DWORD(len(buf))
        if not c.windll.kernel32.QueryFullProcessImageNameW(wt.HANDLE(int(p)), 0, buf, c.byref(size)):
            raise PermissionError("无法验证应用身份")
        stamp = str(proc.GetProcessTimes(p)["CreationTime"])
    finally:
        p.Close()
    name = Path(buf.value).stem.lower()
    title = gui.GetWindowText(h)
    kind = gui.GetClassName(h)
    if (
        name in BLOCK
        or SENSITIVE.search(name + " " + title)
        or not title
        or kind in ("#32770", "ConsoleWindowClass", "Shell_TrayWnd", "Progman", "WorkerW")
        or kind.startswith(("Chrome_", "Windows.UI.", "Mozilla", "CASCADIA_"))
    ):
        raise PermissionError("已排除敏感窗口或不支持的应用")
    return pid, tid, stamp, name, title, kind


def host_in_front():
    current = gui.GetForegroundWindow()
    return current and proc.GetWindowThreadProcessId(current)[1] == os.getpid()


def overlaps(rect, zone):
    left, top, right, bottom = rect
    a, y, x, z = zone
    return left < x and a < right and top < z and y < bottom


def controls(h, zones):
    found, hidden = {}, list(zones)
    origin = gui.ClientToScreen(h, (0, 0))
    client = gui.GetClientRect(h)

    def visit(child, _):
        if not gui.IsWindowVisible(child):
            return True
        if len(found) + len(hidden) > 192:
            raise ValueError("窗口控件过多，请选择较小的窗口")
        left, top, right, bottom = gui.GetWindowRect(child)
        rect = (left - origin[0], top - origin[1], right - origin[0], bottom - origin[1])
        kind = gui.GetClassName(child)
        style = gui.GetWindowLong(child, con.GWL_STYLE)
        editable = "edit" in kind.lower()
        if (
            kind not in ALLOWED
            or not gui.IsWindowEnabled(child)
            or proc.GetWindowThreadProcessId(h)[1] != proc.GetWindowThreadProcessId(child)[1]
            or (editable and (style & con.ES_PASSWORD or message(child, con.EM_GETPASSWORDCHAR)))
            or any(overlaps(rect, z) for z in zones)
            or not overlaps(rect, client)
        ):
            hidden.append(rect)
            return True
        text = label(child) if kind in ("Button", "Static") else ""
        if SENSITIVE.search(text):
            hidden.append(rect)
            return True
        key = str(gui.GetDlgCtrlID(child))
        if key in found or int(key) <= 0:
            key = "n" + str(child)
        found[key] = (child, kind, rect, text, style)
        return True

    gui.EnumChildWindows(h, visit, None)
    found = {k: v for k, v in found.items() if not any(overlaps(v[2], r) for r in hidden)}
    return found, hidden


def capture(h, hidden):
    """Print only the selected client, never the desktop or overlapping windows."""
    import win32ui
    from PySide6.QtCore import QBuffer, QIODevice
    from PySide6.QtGui import QImage, QColor, QPainter

    _, _, width, height = gui.GetClientRect(h)
    if not 1 <= width <= 4096 or not 1 <= height <= 4096:
        raise ValueError("不支持的窗口尺寸")
    if c.windll.user32.IsHungAppWindow(wt.HWND(h)):
        raise PermissionError("窗口没有响应")
    dc = gui.GetDC(h)
    original = win32ui.CreateDCFromHandle(dc)
    memory = original.CreateCompatibleDC()
    bitmap = win32ui.CreateBitmap()
    bitmap.CreateCompatibleBitmap(original, width, height)
    old = memory.SelectObject(bitmap)
    try:
        # Request synchronous client painting. PW_RENDERFULLCONTENT can return
        # a partially composed frame while native child controls are starting.
        if not c.windll.user32.PrintWindow(wt.HWND(h), wt.HDC(memory.GetSafeHdc()), 1):
            raise ValueError("该窗口不允许预览")
        pixels = bitmap.GetBitmapBits(True)
        image = QImage(pixels, width, height, width * 4, QImage.Format_RGB32).copy()
        painter = QPainter(image)
        for left, top, right, bottom in hidden:
            painter.fillRect(left - 2, top - 2, right - left + 4, bottom - top + 4, QColor("#172632"))
        painter.end()
        blob = QBuffer()
        blob.open(QIODevice.WriteOnly)
        image.save(blob, "PNG")
        return base64.b64encode(blob.data()).decode()
    finally:
        memory.SelectObject(old)
        memory.DeleteDC()
        original.DeleteDC()
        gui.DeleteObject(bitmap.GetHandle())
        gui.ReleaseDC(h, dc)


def ocr(png):
    binary = Path(__file__).with_name("LocalOcr.exe")
    r = subprocess.run(
        [binary],
        input=png.encode("ascii"),
        capture_output=True,
        timeout=20,
        creationflags=subprocess.CREATE_NO_WINDOW,
    )
    if r.returncode:
        raise ValueError("Windows 本地 OCR 不可用，请检查语言包或使用原生控件")
    return r.stdout.decode("utf8").strip()[:3500]


def apply(h, target, step, check):
    action = step["action"]
    if action == "switch":
        if gui.GetForegroundWindow() != h:
            try:
                gui.SetForegroundWindow(h)
            except gui.error:
                raise PermissionError("Windows 拒绝切换，请先手动激活已选窗口") from None
        time.sleep(0.06)
        check()
        return
    child, kind, rect, text, style = target
    x, y = (rect[2] - rect[0]) // 2, (rect[3] - rect[1]) // 2

    def verified():
        check()
        if not gui.IsChild(h, child) or not gui.IsWindowEnabled(child):
            raise PermissionError("目标已改变")

    verified()
    if action == "scroll":
        pt = gui.ClientToScreen(child, (x, y))
        message(child, con.WM_MOUSEWHEEL, (step["amount"] * 120 & 65535) << 16, win32api.MAKELONG(*pt))
        return
    if kind == "Button":
        if action != "click":
            raise PermissionError("按钮只支持点击")
        message(child, con.BM_CLICK)
        return
    if "edit" not in kind.lower() or style & con.ES_READONLY:
        raise PermissionError("仅允许输入到可编辑的原生文本框")
    if action == "click" or focus(h) != child:
        message(child, con.WM_LBUTTONDOWN, 1, win32api.MAKELONG(x, y))
        message(child, con.WM_LBUTTONUP, 0, win32api.MAKELONG(x, y))
    verified()
    if focus(h) != child:
        raise PermissionError("输入焦点已改变")
    if action == "type":
        for ch in step["text"]:
            verified()
            if focus(h) != child:
                raise PermissionError("焦点已移走")
            message(child, con.WM_CHAR, ord(ch), 1)
    if action == "key":
        code = KEYS[step["key"]]
        if code in (8, 13):
            message(child, con.WM_CHAR, code, 1)
        else:
            message(child, con.WM_KEYDOWN, code, 1)
            message(child, con.WM_KEYUP, code, 1)


def focus(h):
    class GuiInfo(c.Structure):
        _fields_ = [
            ("size", wt.DWORD),
            ("flags", wt.DWORD),
            ("active", wt.HWND),
            ("focus", wt.HWND),
            ("others", wt.HWND * 4),
            ("rect", wt.RECT),
        ]

    info = GuiInfo()
    info.size = c.sizeof(info)
    tid, _ = proc.GetWindowThreadProcessId(h)
    if not c.windll.user32.GetGUIThreadInfo(tid, c.byref(info)) or info.active != h:
        raise PermissionError("请先切回已授权的窗口")
    return info.focus


def background_capability(target, step: dict, sample: bool) -> str:
    """Restrict automation to native controls with an observable completion condition."""
    if not target:
        return ""
    child,kind,_,_,style = target
    action = step["action"]
    if kind=="Edit" and not style & (con.ES_READONLY|con.ES_PASSWORD):
        if action=="type":
            return "fill"
        if action=="scroll" and style & con.ES_MULTILINE:
            return "scroll"
    if kind=="Button" and action=="click":
        if sample and gui.GetDlgCtrlID(child)==12:
            return "record"
    return ""


def background_apply(h: int, target, step: dict, capability: str, check) -> None:
    child = target[0]
    check()
    if not gui.IsChild(h,child) or not gui.IsWindowEnabled(child):
        raise PermissionError("控件已改变")
    if capability=="fill":
        if message(child,con.WM_GETTEXTLENGTH) or message(child,con.EM_GETSEL):
            raise PermissionError("只填写空白文本框，已有内容或选区已保留")
        value = c.create_unicode_buffer(step["text"])
        check()
        if message(child,con.WM_GETTEXTLENGTH):
            raise PermissionError("输入框已被编辑")
        # Insert at the empty selection. Never replace the entire document.
        message(child,con.EM_REPLACESEL,1,c.addressof(value))
        check()
        ok = label(child)==step["text"]
    elif capability=="scroll":
        top = message(child,con.EM_GETFIRSTVISIBLELINE)
        check()
        message(child,con.EM_LINESCROLL,0,-step["amount"]*3)
        check()
        ok = (message(child,con.EM_GETFIRSTVISIBLELINE)-top)*step["amount"]<0
    elif capability=="record":
        status = gui.GetDlgItem(h,14)
        if label(status)!="等待操作":
            raise PermissionError("该操作已完成或状态未知")
        check()
        # Only this dedicated practice application specifies this command and readback.
        message(h,con.WM_COMMAND,12,child)
        check()
        ok = label(status)=="已记录"
    else:
        raise PermissionError("不支持后台操作")
    if not ok:
        raise PermissionError("已发出操作，回读未能确认效果，请手动检查，未重试")
