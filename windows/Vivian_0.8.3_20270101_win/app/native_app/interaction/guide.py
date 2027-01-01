"""Temporary, non-interactive guide marks for a user's approved native controls."""

from threading import Event, Thread
import time
from ctypes import wintypes

import win32con as con
import win32gui as gui

from . import windows as win


class Guide:
    def __init__(self, validated, windows, expires):
        self.stopped = Event()
        self.until = min(expires, time.monotonic() + 15)
        self.entries = {}
        for i, (step, (h, entry, _)) in enumerate(validated, 1):
            if entry:
                _, stamp, zones = windows[step["window"]]
                self.entries.setdefault(h, []).append(
                    (i, stamp, tuple(zones), step["target"], entry)
                )
        self.frame = (None, [], 0.0)
        self.bands = {}

    def cancel(self):
        self.stopped.set()

    def targets(self, active):
        """Sample only a selected foreground target. Never record or relay a screenshot."""
        if self.stopped.is_set() or time.monotonic() >= self.until:
            self.cancel()
            return []
        items = self.entries.get(active)
        if not items:
            return []
        try:
            _, identity, zones, _, _ = items[0]
            if gui.IsIconic(active) or win.process(active) != identity:
                self.cancel()
                return []
            allowed, _ = win.controls(active, zones)
            _, _, width, height = gui.GetClientRect(active)
            seen = set()
            result = []
            for step, _, _, key, entry in items:
                current = allowed.get(key)
                if not current or current[:2] != entry[:2] or current[3:] != entry[3:]:
                    self.cancel()
                    return []
                # L1 can follow a moved control. L2 still revalidates the exact approved rectangle.
                if entry[0] in seen:
                    continue
                seen.add(entry[0])
                left, top, right, bottom = current[2]
                if not (0 <= left < right <= width and 0 <= top < bottom <= height):
                    continue
                result.append(
                    (
                        step,
                        (
                            *gui.ClientToScreen(active, (left, top)),
                            *gui.ClientToScreen(active, (right, bottom)),
                        ),
                    )
                )
            return result if not self.stopped.is_set() else []
        except (OSError, gui.error, ValueError, RuntimeError):
            self.cancel()
            return []

    def start(self):
        from PySide6.QtCore import QTimer
        from PySide6.QtWidgets import QApplication

        app = QApplication.instance()
        if not self.entries or not isinstance(app, QApplication) or app.closingDown():
            self.cancel()
            return False
        QTimer.singleShot(0, app, self.install)
        return True

    def _watch(self):
        # Window messages may be slow. Do not wait for them on Qt's UI thread.
        try:
            while not self.stopped.is_set() and time.monotonic() < self.until:
                foreground = gui.GetForegroundWindow()
                marks = self.targets(foreground)
                visible = []
                for number,box in marks:
                    x,y,r,b = box
                    try:
                        if all(gui.GetAncestor(gui.WindowFromPoint((px,py)),2)==foreground
                               for px in (x+2,(x+r)//2,r-3) for py in (y+2,(y+b)//2,b-3)):
                            visible.append((number,box))
                    except gui.error:
                        continue
                marks = visible
                self.frame = (foreground, marks, time.monotonic())
                self.stopped.wait(0.12)
        finally:
            self.cancel()

    def install(self):
        from PySide6.QtCore import QTimer
        from PySide6.QtWidgets import QApplication

        if self.stopped.is_set():
            return
        self.timer = QTimer(QApplication.instance())
        # Keep this session alive until its last GUI tick has closed every mark.
        self.timer.timeout.connect(lambda: self._draw())
        self.timer.start(40)
        Thread(target=self._watch, name="desktop-guide", daemon=True).start()

    def _draw(self):
        expected, marks, at = self.frame
        now = time.monotonic()
        if now >= self.until:
            self.cancel()
        try:
            if self.stopped.is_set() or now - at > 0.4 or gui.GetForegroundWindow() != expected:
                marks = []
            keys = {index for index, _ in marks}
            for index in set(self.bands) - keys:
                self.bands.pop(index).close()
            for index, rect in marks:
                if self.stopped.is_set() or gui.GetForegroundWindow() != expected:
                    break
                band = self.bands.get(index)
                if band is None:
                    self.bands[index] = band = _band(index)
                left, top, right, bottom = rect
                if band.native_box != rect:
                    band.native_box = rect
                    # Qt paints in logical pixels. Win32 reports the target's native rectangle.
                    scale = band.devicePixelRatioF()
                    band.resize(
                        max(1, round((right - left) / scale)), max(1, round((bottom - top) / scale))
                    )
                    gui.SetWindowPos(
                        int(band.winId()),
                        con.HWND_TOPMOST,
                        left,
                        top,
                        right - left,
                        bottom - top,
                        con.SWP_NOACTIVATE | con.SWP_NOOWNERZORDER,
                    )
                if not band.isVisible():
                    band.show()
                band.update()
        except (RuntimeError, gui.error):
            self.cancel()
        if self.stopped.is_set():
            for band in self.bands.values():
                band.close()
            self.bands.clear()
            self.timer.stop()
            self.timer.deleteLater()


def _band(number):
    from PySide6.QtCore import QRectF, Qt, QPointF
    from PySide6.QtGui import QColor, QPainter, QPen, QPolygonF
    from PySide6.QtWidgets import QWidget

    class Band(QWidget):
        def __init__(self):
            flags = Qt.WindowType
            super().__init__(
                None,
                flags.Tool
                | flags.FramelessWindowHint
                | flags.WindowStaysOnTopHint
                | flags.WindowTransparentForInput
                | flags.WindowDoesNotAcceptFocus
                | flags.NoDropShadowWindowHint,
            )
            self.native_box = None
            self.born = time.monotonic()
            self.setWindowTitle("Vivian · 仅指导")
            attr = Qt.WidgetAttribute
            for item in (
                attr.WA_TranslucentBackground,
                attr.WA_TransparentForMouseEvents,
                attr.WA_ShowWithoutActivating,
                attr.WA_DeleteOnClose,
            ):
                self.setAttribute(item)
            self.setAttribute(attr.WA_QuitOnClose, False)
            self.setFocusPolicy(Qt.FocusPolicy.NoFocus)

        def nativeEvent(self, event_type, message):
            if bytes(event_type) == b"windows_generic_MSG":
                if wintypes.MSG.from_address(int(message)).message == con.WM_NCHITTEST:
                    return True, con.HTTRANSPARENT
            return False, 0

        def paintEvent(self, event):
            painter = QPainter(self)
            try:
                painter.setRenderHint(QPainter.RenderHint.Antialiasing)
                outline = QRectF(self.rect()).adjusted(2, 2, -2, -2)
                for color, size in (("#ffffff", 4), ("#dc5807", 2.5)):
                    painter.setPen(QPen(QColor(color), size))
                    painter.drawRoundedRect(outline, 5, 5)
                t = min(1,(time.monotonic()-self.born)/.42)
                p = QPointF(self.width()*(.5-.34*(1-t)**3),self.height()*.5)
                painter.setPen(QPen(QColor("#09796c"),1.5,Qt.PenStyle.DotLine))
                painter.drawLine(QPointF(self.width()*.16,p.y()),p)
                painter.setPen(QPen(QColor("white"),1.6))
                painter.setBrush(QColor("#09796c"))
                scale = min(1.,self.height()/36)
                painter.drawPolygon(QPolygonF([p+QPointF(dx*scale,dy*scale) for dx,dy in
                    ((0,0),(5,15),(8,10),(14,15),(17,12),(11,7),(16,5))]))
                if self.width() >= 42 and self.height() >= 18:
                    badge = QRectF(self.width() - 25, 0.0, 25.0, min(21, self.height()))
                    painter.setPen(Qt.PenStyle.NoPen)
                    painter.setBrush(QColor("#aa3e04"))
                    painter.drawRoundedRect(badge, 4, 4)
                    painter.setPen(QColor("white"))
                    font = painter.font()
                    font.setBold(True)
                    font.setPixelSize(12)
                    painter.setFont(font)
                    painter.drawText(badge, Qt.AlignmentFlag.AlignCenter, str(number))
            finally:
                painter.end()

    return Band()
