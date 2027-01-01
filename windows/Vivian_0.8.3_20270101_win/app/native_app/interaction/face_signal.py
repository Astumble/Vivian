"""Short-lived, calibrated events. No face geometry is returned."""

import time


class Tracker:
    def __init__(self):
        self.base = (0.0, 0.0)
        self.previous = self.event = ""
        self.frames = 0
        self.mouth = None
        self.gone = False
        self.dipped = self.last_nod = 0

    def feed(
        self,
        *,
        count: int = 1,
        light: float = 120,
        yaw: float = 0,
        pitch: float = 0,
        smile: float = 0,
        mouth: float = 0,
        quality: float = 1,
        calibrate: bool = False,
    ) -> dict:
        now = time.monotonic()
        valid = count == 1 and 38 <= light <= 235 and quality >= 0.6
        if valid and calibrate:
            self.base = yaw, pitch
            self.dipped = 0
        x, y = yaw - self.base[0], pitch - self.base[1]
        if not valid:
            self.dipped = 0
            tag = "unknown" if count or light < 38 or light > 235 else "away"
            self.event = "unknown"
        elif abs(x) > 22:
            tag = "turn"
        else:
            if y > 11:
                self.dipped = now
            elif abs(y) < 6 and 0 < now - self.dipped < 1.1:
                self.last_nod, self.dipped = now, 0
            tag = (
                "nod"
                if now - self.last_nod < 0.5
                else "smile"
                if smile > 0.43
                else "back"
                if self.gone
                else "front"
            )
        self.frames = self.frames + 1 if self.previous == tag else 1
        self.previous = tag
        if self.frames >= (12 if tag == "away" else 3):
            self.event = tag
            if tag == "away":
                self.gone = True
            elif tag == "back" and self.frames >= 6:
                self.gone = False
        stable = valid and self.event == tag
        moving = (
            stable
            and self.mouth is not None
            and max(mouth, self.mouth) > 0.12
            and abs(mouth - self.mouth) >= 0.045
        )
        self.mouth = mouth if stable else None
        return dict(
            event=self.event,
            reliable=stable,
            multiple=count > 1,
            front=stable and abs(x) < 17 and abs(y) < 16,
            talking=moving,
            quality=round(quality, 2) if stable else 0,
            at=now,
        )
