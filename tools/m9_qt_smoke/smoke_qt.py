import os, sys
from PySide6.QtCore import QTimer, QUrl, Qt
from PySide6.QtWidgets import QApplication, QMainWindow, QVBoxLayout, QWidget
from PySide6.QtWebEngineWidgets import QWebEngineView

os.environ.setdefault("QTWEBENGINE_CHROMIUM_FLAGS", "--no-sandbox --disable-gpu")
QApplication.setAttribute(Qt.AA_ShareOpenGLContexts)
app = QApplication(sys.argv)
win = QMainWindow()
win.setWindowTitle("M9 QtWebEngine smoke")
win.setGeometry(120, 80, 800, 600)
view = QWebEngineView(win)
box = QWidget(); layout = QVBoxLayout(box); layout.addWidget(view)
win.setCentralWidget(box)

def load_ok(ok):
    print("load_finished=", ok, flush=True)
    view.page().runJavaScript("document.title", lambda t: print("title=", t, flush=True))

def capture():
    image = win.grab()
    path = os.path.abspath(".m9-tmp/qt-smoke.png")
    image.save(path)
    print("captured=", path, image.width(), image.height(), flush=True)
    app.quit()

view.loadFinished.connect(load_ok)
view.load(QUrl("http://127.0.0.1:18700/"))
QTimer.singleShot(4000, capture)
win.show()
app.exec()
print("qt-smoke-done", flush=True)
