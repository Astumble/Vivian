"""Desktop stage owned by Qt. Click-through never affects the recovery controls."""
from queue import Empty
from native_app import companion

from PySide6.QtCore import QEvent, QTimer, Qt, QUrl, QPoint
from PySide6.QtGui import QColor
from PySide6.QtWebEngineCore import QWebEngineUrlRequestInterceptor
from PySide6.QtWebEngineWidgets import QWebEngineView
from PySide6.QtWidgets import QHBoxLayout, QPushButton, QWidget

FLAGS = Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint


class StageOnly(QWebEngineUrlRequestInterceptor):
    def __init__(self, parent, port):
        super().__init__(parent)
        self.port = port

    def interceptRequest(self, info):
        url = info.requestUrl()
        if url.scheme() in ("blob", "data", "about"):
            return
        if url.scheme() != "http" or url.host() != "127.0.0.1" or url.port() != self.port:
            info.block(True)
        elif self.port == companion.STAGE_PORT and companion.STAGE_KEY:
            info.setHttpHeader(b"X-Vivian-Stage", companion.STAGE_KEY)


class Grip(QPushButton):
    def mousePressEvent(self, event):
        self.offset = event.globalPosition().toPoint() - self.window().pos()

    def mouseMoveEvent(self, event):
        if event.buttons() & Qt.LeftButton and hasattr(self, "offset"):
            self.window().place(event.globalPosition().toPoint() - self.offset)


class PetBar(QWidget):
    def __init__(self, owner, port):
        super().__init__(None, FLAGS)
        self.owner = owner
        self.port = port
        self.setWindowTitle("VivianAgent · 桌宠控制")
        self.setAttribute(Qt.WA_DeleteOnClose)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.view = QWebEngineView()
        self.view.installEventFilter(self)
        self.view.setWindowTitle("VivianAgent · 桌宠舞台")
        self.view.setWindowFlags(FLAGS)
        self.view.setAttribute(Qt.WA_TranslucentBackground)
        self.view.setAttribute(Qt.WA_ShowWithoutActivating)
        self.view.page().setBackgroundColor(QColor(Qt.transparent))
        self.guard = StageOnly(self.view, port)
        self.view.page().setUrlRequestInterceptor(self.guard)
        self.view.setUrl(QUrl(f"http://127.0.0.1:{port}/pet.html"))
        self.view.page().renderProcessTerminated.connect(lambda *_: self.close())
        row = QHBoxLayout(self)
        row.setContentsMargins(5, 3, 5, 3)
        row.setSpacing(2)
        self.setStyleSheet("QWidget{background:#edf3ee;color:#245d53} QPushButton{padding:5px 9px;"
                           "border:0;border-radius:5px} QPushButton:hover{background:#dcebe3}")
        row.addWidget(Grip("⠿ 移动"))
        for title, action in [("−", lambda: self.zoom(.9)), ("+", lambda: self.zoom(1.1)),
                              ("穿透", self.toggle), ("×", self.close)]:
            btn = QPushButton(title)
            btn.clicked.connect(action)
            row.addWidget(btn)
            if title == "穿透":
                self.mode = btn
        self.adjustSize()
        area = self.screen().availableGeometry()
        self.view.resize(396, 578)
        self.place(area.bottomRight() - QPoint(330, min(640, area.height())))
        self.zoom(1)
        self.view.show()
        self.show()
        owner.visible = True

    def place(self, pos):
        area = self.screen().availableGeometry()
        self.move(max(area.left(), min(pos.x(), area.right() - self.width())),
                  max(area.top(), min(pos.y(), area.bottom() - self.height() - self.view.height())))
        self.view.move(self.x() + (self.width() - self.view.width()) // 2, self.y() + self.height())

    def zoom(self, factor):
        height = min(self.screen().availableGeometry().height() - self.height(), max(250, int(self.view.height()*factor)))
        self.view.resize(round(height*480/700), height)
        self.place(self.pos())

    def toggle(self):
        self.owner.through = not self.owner.through
        self.view.setWindowFlag(Qt.WindowTransparentForInput, self.owner.through)
        self.view.show()
        self.place(self.pos())
        self.mode.setText("恢复" if self.owner.through else "穿透")

    def eventFilter(self, obj, event):
        if obj is self.view and event.type() == QEvent.Close:
            self.view.removeEventFilter(self)
            QTimer.singleShot(0, self.close)
        return super().eventFilter(obj, event)

    def closeEvent(self, event):
        self.view.removeEventFilter(self)
        self.owner.visible = self.owner.through = False
        self.owner.pet = None
        self.view.close()
        self.view.deleteLater()
        super().closeEvent(event)


def attach(app, room):
    def check():
        while True:
            try:
                _, port, enabled = room.commands.get_nowait()
            except Empty:
                return
            if enabled and room.port == port and not room.pet:
                room.pet = PetBar(room, port)
            elif not enabled and room.pet and room.pet.port == port:
                room.pet.close()

    timer = QTimer(app)
    timer.timeout.connect(check)
    timer.start(100)
    app.aboutToQuit.connect(lambda: room.pet.close() if room.pet else None)
