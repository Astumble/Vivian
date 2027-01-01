"""Visible opt-in device indicator and a lock-screen revocation path independent of JS."""

import ctypes as c
from ctypes import wintypes
from threading import Thread

from PySide6.QtCore import QTimer, Qt
from PySide6.QtWidgets import QMenu, QStyle, QSystemTrayIcon, QWidget


class Indicator(QWidget):
    def __init__(self, host):
        super().__init__(None, Qt.WindowType.Tool)
        self.setAttribute(Qt.WidgetAttribute.WA_QuitOnClose, False)
        self.host = host
        self.tray = QSystemTrayIcon(self.style().standardIcon(QStyle.StandardPixmap.SP_MediaStop), self)
        self.menu = QMenu(self)
        for label, op in (
            ("关闭摄像头", "face.stop"),
            ("关闭麦克风", "listen.mute"),
            ("全部停止", "all.stop"),
        ):
            self.menu.addAction(label, lambda checked=False, action=op: self.stop(action))
        self.tray.setContextMenu(self.menu)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.refresh)
        self.timer.start(180)
        self.hwnd = wintypes.HWND(int(self.winId()))
        self.registered = bool(c.windll.wtsapi32.WTSRegisterSessionNotification(self.hwnd, 0))
        host.protected = self.registered and self.tray.isSystemTrayAvailable()

    def refresh(self) -> None:
        session = self.host.live
        active = []
        if session:
            if session.listener.mode != "off":
                active.append("麦克风" if session.listener.open else "语音待命")
            if session.controls.camera.proc:
                active.append("摄像头")
        self.tray.setToolTip("Vivian · " + " / ".join(active) + " · 右键关闭")
        self.tray.setVisible(bool(active))

    def stop(self, op: str) -> None:
        session = self.host.live
        if session:
            if op == "all.stop":
                session.listener.stop.set()
                session.controls.epoch = ""
                session.controls.auto = False
                session.controls.camera.remote = False
                session.controls.camera.greet = False
                session.controls.camera.stop()
                session.desk.stop()
                session.speech.cancel()
            Thread(
                target=self.host.request, args=(dict(version=1, op=op, args={}),), daemon=True
            ).start()

    def nativeEvent(self, kind, message):
        msg = wintypes.MSG.from_address(int(message))
        if msg.message == 0x02B1 and msg.wParam in (2, 4, 6, 7):
            self.stop("all.stop")
        return False, 0

    def shutdown(self) -> None:
        self.timer.stop()
        self.tray.hide()
        if self.registered:
            c.windll.wtsapi32.WTSUnRegisterSessionNotification(self.hwnd)
