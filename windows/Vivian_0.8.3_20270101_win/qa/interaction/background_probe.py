"""Twenty isolated measured native tasks. No global input or window activation."""

import ctypes
import json
from pathlib import Path
import sys
import time
import threading
import win32api
import win32gui as gui
import win32con as con
import win32process

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / p) for p in (".", "app", "app/src", "harness/python/sdk/src")]
from native_app.interaction.desktop import Desk
from native_app.interaction.windows import label, message


def main() -> None:
    desk = Desk()
    try:
        a, b = desk.samples()
        ha, hb = desk.local_handle(a), desk.local_handle(b)
        assert all(win32process.GetWindowThreadProcessId(h)[1] == desk.sample_pid for h in (ha, hb))
        left, right = gui.GetDlgItem(ha, 11), gui.GetDlgItem(hb, 11)
        for j in range(20):
            for child, value in ((left, ""), (right, ""), (gui.GetDlgItem(hb, 14), "等待操作")):
                assert win32process.GetWindowThreadProcessId(child)[1] == desk.sample_pid
                buf = ctypes.create_unicode_buffer(value)
                assert message(child, con.WM_SETTEXT, 0, ctypes.addressof(buf))
            content = "第一行" + "測试" * 72
            steps = [
                dict(window=b, action="type", target="11", text=content),
                dict(window=b, action="scroll", target="11", amount=1),
                dict(window=b, action="click", target="12"),
            ]
            before = (gui.GetForegroundWindow(), win32api.GetCursorPos())

            def type_left():
                for ch in "这是独立输入的二十次任务":
                    message(left, con.WM_CHAR, ord(ch), 1)
                    time.sleep(0.002)

            writer = threading.Thread(target=type_left)
            writer.start()
            desk.authorize([b], 2, True, background=True)
            try:
                result = desk.plan(steps)
            finally:
                writer.join()
            after = (gui.GetForegroundWindow(), win32api.GetCursorPos())
            row = dict(
                trial=j + 1,
                foreground=before[0] == after[0],
                cursor=before[1] == after[1],
                left=label(left) == "这是独立输入的二十次任务",
                right=label(right) == content,
                verified=sum(r["verified"] and r["background"] for r in result["observations"]),
                revoked=not desk.grants,
            )
            print(json.dumps(row), flush=True)
            assert all(row.values()) and row["verified"] == 3
    finally:
        desk.close()


if __name__ == "__main__":
    main()
