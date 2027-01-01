"""Coalesce device updates without blocking input, rendering, or the affect worker."""
from importlib import import_module
from threading import Condition, Thread
import time

from .generator import as_frames


def subscribe(room):
    try:
        source = import_module("native_app.interaction.affect")
    except ModuleNotFoundError as error:
        if error.name != "native_app.interaction.affect":
            raise
        return None
    return Follow(room, source)


def valid(row: dict) -> bool:
    return (isinstance(row, dict) and type(row.get("opid")) is int and row["opid"] > 0
            and type(row.get("mask")) is int and 1 <= row["mask"] <= 7
            and all(type(row.get(k)) in (int, float) and lo <= row[k] <= 1
                    for k, lo in (("valence", -1), ("arousal", 0), ("confidence", 0))))


class Follow:
    def __init__(self, room, source):
        self.room, self.source, self.stage = room, source, room.stage
        self.wake = Condition()
        self.closed = False
        self.pending = None
        self.epoch = 0
        self.draft_parent = 0
        self.unsubscribe = source.subscribe(self.offer)
        self.worker = Thread(target=self._run, daemon=True, name="live2d-affect")
        self.worker.start()

    def offer(self, row: dict) -> None:
        with self.wake:
            if self.closed or self.room.paused:
                return
            self.pending = (dict(row) if valid(row) else {}, self.epoch, self.stage.generation)
            self.wake.notify()

    def current_text(self) -> dict:
        row = self.source.latest()
        if valid(row) and row["mask"] & 1:
            self.draft_parent = row["opid"]
            return row
        return {}

    def reset(self) -> None:
        with self.wake:
            self.epoch += 1
            self.pending = None
            self.wake.notify()
        self.source.reset()

    def close(self) -> None:
        with self.wake:
            self.closed = True
            self.pending = None
            self.wake.notify()
        self.unsubscribe()
        self.worker.join(timeout=.3)

    def _run(self):
        next_at = 0.
        last = 0
        while True:
            with self.wake:
                self.wake.wait_for(lambda: self.closed or self.pending is not None)
                if self.closed:
                    return
                row, epoch, generation = self.pending
                remaining = next_at - time.monotonic()
                if row and remaining > 0:
                    self.wake.wait(remaining)
                    continue
                self.pending = None
            stage = self.stage
            with stage.change:
                if (self.closed or self.room.paused or stage.closed or epoch != self.epoch
                        or stage is not self.room.stage or stage.generation != generation):
                    continue
                if not row or row["opid"] == self.draft_parent or (row["mask"] & 1 and not self.room.drafts.semantic):
                    # A verified draft already generated a trajectory for this observation.
                    if "affect" in stage.cues:
                        stage.attend("affect", "")
                    next_at = 0.
                    continue
                if row["opid"] <= last or self.source.latest().get("opid") != row["opid"]:
                    continue
                if stage.cues.get("draft", {}).get("until", 0) > time.time():
                    if "affect" in stage.cues:
                        stage.attend("affect", "")
                    continue
                if stage.packet.get("started", 0) + stage.packet["duration"] > time.time():
                    continue
                last = row["opid"]
                a, c = row["arousal"], row["confidence"]
                v = row["valence"] * c if row["mask"] & 5 else 0.
                signal = [v, a, c, .6*c, .7*v - .35*a, .45*c + .3*v, a, self.room.policy.affect()]
                duration = 1.9 - .5*a
                clip = self.room.motions.generate(signal, duration, last)
                gain = self.room.policy.calibrate(stage.profile["model"])["gain"]
                stage.attend("affect", "follow", dict(duration=duration, opid=clip["opid"],
                                                     frames=as_frames(clip["points"], duration, gain)))
                next_at = time.monotonic() + .68*duration
