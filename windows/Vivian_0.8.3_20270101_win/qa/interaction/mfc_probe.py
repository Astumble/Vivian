"""Check a standard MFC document/view in a separate process. No user document is opened."""

import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import threading
import time

import win32api
import win32con as con
import win32gui as gui
import win32process


def run_document() -> None:
    # This process uses the stock PythonWin document, frame and CEditView.
    # No Vivian imports, window procedure, automation commands or test controls.
    import win32ui
    from pywin.mfc import docview

    frame = win32ui.CreateFrame()
    frame.CreateWindow(None, "临时空白文档", con.WS_OVERLAPPEDWINDOW, (40, 40, 400, 190), None)
    template = docview.DocTemplate()
    document = docview.Document(template)
    view = docview.EditView(document)
    view.CreateWindow(frame)
    frame.RecalcLayout()
    handle = frame.GetSafeHwnd()
    done = threading.Event()

    def wait_for_exit():
        sys.stdin.buffer.read()
        done.set()

    threading.Thread(target=wait_for_exit, daemon=True).start()
    try:
        gui.ShowWindow(handle, con.SW_SHOWNOACTIVATE)
        gui.UpdateWindow(handle)
        print(json.dumps([os.getpid(), os.getppid(), handle]), flush=True)
        until = time.monotonic() + 18
        while not done.wait(0.004) and time.monotonic() < until:
            if gui.PumpWaitingMessages() or not gui.IsWindow(handle):
                return
        value = view.GetWindowText()
        print(
            json.dumps(dict(length=len(value), digest=hashlib.sha256(value.encode()).hexdigest())),
            flush=True,
        )
    finally:
        if gui.IsWindow(handle):
            document.SetModifiedFlag(0)
            frame.DestroyWindow()


def verify() -> None:
    root = Path(__file__).resolve().parents[2]
    sys.path[:0] = [str(root / p) for p in (".", "app", "app/src", "harness/python/sdk/src")]
    from native_app.interaction.desktop import Desk
    from native_app.interaction import windows

    desk = Desk()
    foreground = gui.GetForegroundWindow()
    cursor = win32api.GetCursorPos()
    content = "这是临时文档，检查后台填写与回读。"
    child = subprocess.Popen(
        [sys.executable, "-I", "-B", "-X", "utf8", __file__, "--document"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        creationflags=subprocess.CREATE_NO_WINDOW,
    )
    try:
        pid, parent, handle = json.loads(child.stdout.readline())
        assert child.pid in (pid, parent) and gui.GetForegroundWindow() == foreground
        assert win32process.GetWindowThreadProcessId(handle)[1] == pid and foreground != handle
        key = desk.pin(handle)
        assert not desk.sample_process
        items, _ = windows.controls(handle, [])
        [(target, (edit, kind, _, _, style))] = list(items.items())
        assert kind == "Edit" and style & con.ES_MULTILINE and windows.label(edit) == ""
        assert win32process.GetWindowThreadProcessId(edit)[1] == pid
        step = dict(window=key, action="type", target=target, text=content)
        desk.authorize([key], 2, True, background=True)
        result = desk.plan([step])
        [receipt] = result["observations"]
        assert receipt["verified"] and receipt["background"]
        assert not desk.grants and windows.label(edit) == content
        desk.authorize([key], 2, True, background=True)
        try:
            desk.plan([step])
        except PermissionError:
            assert not desk.grants and windows.label(edit) == content
        else:
            raise AssertionError("second write should be blocked")
        desk.authorize([key], 2, True, background=True)
        pending = desk.plan([dict(window=key, action="click", target=target)])
        assert pending["status"] == "pending" and pending["foreground"]
        desk.confirm(pending["token"], False)
        assert not desk.grants and gui.GetForegroundWindow() == foreground
        assert win32api.GetCursorPos() == cursor
        child.stdin.close()
        assert child.wait(6) == 0
        document = json.loads(child.stdout.readline())
        assert document["digest"] == hashlib.sha256(content.encode()).hexdigest()
        try:
            desk.local_handle(key)
        except PermissionError:
            stale_rejected = True
        else:
            raise AssertionError("closed document handle accepted")
        print(
            json.dumps(
                dict(
                    pid=pid,
                    control=kind,
                    target=target,
                    document=document,
                    verified=True,
                    foreground_unchanged=gui.GetForegroundWindow() == foreground,
                    cursor_unchanged=win32api.GetCursorPos() == cursor,
                    refused_second=True,
                    declined_foreground=True,
                    stale_rejected=stale_rejected,
                )
            )
        )
    finally:
        desk.close()
        child.stdin.close()
        child.wait(22)
        child.stdout.close()


if __name__ == "__main__":
    if sys.argv[1:] == ["--document"]:
        run_document()
    else:
        verify()
