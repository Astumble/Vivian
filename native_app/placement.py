"""Save desktop geometry in Qt logical coordinates, including negative screen origins."""
import json
import os
from pathlib import Path
from PySide6.QtCore import QByteArray, QEvent, QObject, QTimer
from vivian_agent.shared.atomic_io import write_json_atomic


class Placement(QObject):
    def __init__(self, window, note_id):
        super().__init__(window)
        self.window = window
        root = Path(os.environ.get("FUSION_WORKSPACE", Path(__file__).resolve().parents[1]))
        self.path = root / "native_app" / ".runtime" / "geometry" / (note_id + ".json")
        if self.path.is_file():
            try:
                data = json.loads(self.path.read_text(encoding="utf-8"))
                window.restoreGeometry(QByteArray.fromBase64(data["geometry"].encode("ascii")))
            except (ValueError, KeyError, OSError):
                pass
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self.save)
        window.installEventFilter(self)

    def eventFilter(self, obj, event):
        if event.type() in (QEvent.Type.Resize, QEvent.Type.Move):
            self.timer.start(300)
        elif event.type() == QEvent.Type.Close:
            self.timer.stop()
            self.save()
        return False

    def save(self):
        value = bytes(self.window.saveGeometry().toBase64()).decode("ascii")
        write_json_atomic(self.path, {"geometry": value})

