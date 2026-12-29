"""Exercise only the two sample apps. No screenshots of the screen or global input."""

# ruff: noqa: E402 - load the local workbench under the isolated interpreter
import json
from pathlib import Path
import sys
import tempfile
from threading import Thread
import time

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / p) for p in (".", "app", "app/src", "harness/python/sdk/src")]
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication
import win32con as con
import win32api
import win32gui as gui
from native_app.interaction.desktop import Desk
from native_app.interaction.windows import label


def main():
    app = QApplication([sys.argv[0]])
    app.setQuitOnLastWindowClosed(False)
    area = ROOT / "reports/desktop_guide"
    area.mkdir(exist_ok=True)
    out = Path(tempfile.mkdtemp(prefix="guide-", dir=area))

    def log(event, **row):
        entry = dict(event=event, **row)
        with (out / "events.jsonl").open("a", encoding="utf8") as fd:
            fd.write(json.dumps(entry, ensure_ascii=False) + "\n")
        print(json.dumps(entry, ensure_ascii=False), flush=True)

    def wait(fn, seconds=4):
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            app.processEvents()
            if fn():
                return
            time.sleep(0.01)
        raise TimeoutError("未取得目标状态")

    desk = Desk()
    try:
        a, b = desk.samples()
        first, second = desk.local_handle(a), desk.local_handle(b)
        assert first and second
        log("samples", dir=out.name)
        steps = [
            dict(window=a, action="click", target="11"),
            dict(window=a, action="click", target="12"),
        ]
        assert "15" not in [r["id"] for r in desk.observe(a)["targets"]]
        desk.authorize([a], 1)
        result = []
        # Exercise the same transition from a host worker into Qt's main thread.
        thread = Thread(target=lambda: result.append(desk.plan(steps)))
        thread.start()
        wait(lambda: not thread.is_alive())
        assert result[0]["highlight"]
        guide = desk.guide
        assert not guide.targets(second) and len(guide.targets(first)) == 2
        log("selection", restricted_to_first=True, excluded_password=True)
        # Request foreground only for our own practice application. Windows may refuse.
        try:
            gui.SetForegroundWindow(first)
        except gui.error:
            pass
        foreground = gui.GetForegroundWindow() == first
        if not foreground:
            # A background desktop cannot activate windows. Feed only the measured
            # sample identity to the guard in this test process to verify painting.
            log(
                "foreground",
                native=False,
                reason="Windows refused activation, using sample-only foreground fixture",
            )
            from native_app.interaction import guide as display

            factory = display._band

            def offscreen(n):
                band = factory(n)
                band.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
                return band

            display._band = offscreen
            original = gui.GetForegroundWindow
            selected = [first]
            gui.GetForegroundWindow = lambda: selected[0]
        else:
            log("foreground", native=True)
        try:
            wait(lambda: len(guide.bands) == 2)
            wait(lambda: all(b.isVisible() for b in guide.bands.values()))
            time_ready = time.monotonic() + 0.2
            wait(lambda: time.monotonic() >= time_ready)
            assert gui.GetForegroundWindow() == first
            for n, band in guide.bands.items():
                hwnd = int(band.winId())
                style = gui.GetWindowLong(hwnd, con.GWL_EXSTYLE)
                assert style & 0x08000000 and style & con.WS_EX_TRANSPARENT
                assert band.testAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
                measured = gui.GetWindowRect(hwnd)
                target = gui.GetWindowRect(gui.GetDlgItem(first, 10 + n))
                assert all(abs(x - y) <= 2 for x, y in zip(measured, target)), (measured, target)
                image = band.grab()
                assert image.save(str(out / f"band-{n}.png"))
                alpha = image.toImage().pixelColor(image.width() // 2, image.height() // 2).alpha()
                mid = ((target[0] + target[2]) // 2, (target[1] + target[3]) // 2)
                direct = (
                    gui.WindowFromPoint(mid) == gui.GetDlgItem(first, 10 + n)
                    if foreground
                    else None
                )
                hit = gui.SendMessage(hwnd, con.WM_NCHITTEST, 0, win32api.MAKELONG(*mid))
                log(
                    "mark",
                    index=n,
                    box=list(target),
                    native_box=list(measured),
                    size=[image.width(), image.height()],
                    transparent_to_input=True,
                    alpha=alpha,
                    response=hit,
                    hit_test_matches=direct,
                )
                assert alpha == 0 and abs(image.width() - (target[2] - target[0])) <= 2
                assert abs(image.height() - (target[3] - target[1])) <= 2
                assert hit == con.HTTRANSPARENT
            assert not label(gui.GetDlgItem(first, 11))
            assert label(gui.GetDlgItem(first, 14)) == "等待操作"
            if foreground:
                try:
                    gui.SetForegroundWindow(second)
                except gui.error:
                    pass
                if gui.GetForegroundWindow() != second:
                    raise RuntimeError("Windows 拒绝在两个练习窗口之间切换")
            else:
                selected[0] = second
            wait(lambda: not guide.bands)
            desk.stop()
            wait(guide.stopped.is_set)
            assert not desk.status()["grants"] and not guide.targets(first)
            log(
                "done",
                focus_unchanged=True,
                contents_unchanged=True,
                other_window_hidden=True,
                revoked=True,
            )
        finally:
            if not foreground:
                gui.GetForegroundWindow = original
                display._band = factory
    finally:
        desk.close()
        end = time.monotonic() + 0.24
        wait(lambda: time.monotonic() >= end)


if __name__ == "__main__":
    main()
