"""In-process change notifications. Flow files remain the recovery source."""
import threading
import time
from collections import deque


class Activity:
    def __init__(self):
        self.condition = threading.Condition()
        self.sequence = 0
        self.events = deque(maxlen=256)

    def publish(self, run_id, note_id, kind, **details):
        with self.condition:
            self.sequence += 1
            self.events.append(dict(seq=self.sequence, run=run_id, note=note_id, kind=kind,
                                    published_ms=time.time_ns() // 1_000_000, **details))
            self.condition.notify_all()

    def changes(self, after, wait=15):
        with self.condition:
            self.condition.wait_for(lambda: self.sequence != after, timeout=wait)
            return {"ok": True, "seq": self.sequence,
                    "reset": after > self.sequence or after < self.sequence - len(self.events),
                    "events": [event for event in self.events if event["seq"] > after]}

