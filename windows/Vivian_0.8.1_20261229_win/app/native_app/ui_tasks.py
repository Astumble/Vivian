"""Deliver bounded background work back to the Qt owner thread."""
from concurrent.futures import ThreadPoolExecutor
import logging

from PySide6.QtCore import QObject, Signal, Qt


class UiTasks(QObject):
    finished = Signal(object, object)

    def __init__(self, parent, name):
        super().__init__(parent)
        self.executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix=name)
        self.finished.connect(self.deliver, Qt.ConnectionType.QueuedConnection)

    def submit(self, compute, apply):
        def completed(future):
            if future.cancelled():
                return
            try:
                value = future.result()
            except Exception as error:
                logging.getLogger(__name__).debug("Desktop task failed: %s", type(error).__name__)
                value = None
            self.finished.emit(apply, value)
        self.executor.submit(compute).add_done_callback(completed)

    def deliver(self, apply, value):
        apply(value)
