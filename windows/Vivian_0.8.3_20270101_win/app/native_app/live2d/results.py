"""Acknowledge an action only after the receiving surface has drawn its frame."""

from dataclasses import dataclass, replace
import time

from .learning import ACTIONS
from .generator import report


@dataclass(frozen=True)
class Pending:
    ticket: int
    action: int
    seq: int
    surface: str
    deadline: float
    opid: int


class Results:
    """Called under the stage condition. A superseded or expired delivery reports zero."""

    def __init__(self) -> None:
        self.pending: dict[str, Pending] = {}
        self.next_ticket = 0
        self.last = {}

    def finish(self, lane: str, rendered: bool = False, observed: dict | None = None) -> None:
        item = self.pending.pop(lane, None)
        if item is None:
            return
        if item.opid:
            self.last = dict(opid=item.opid, rendered=int(rendered), **(observed or {}))
            report("result", **self.last)
        if item.action < 0:
            return
        try:
            from native_app import inspector_feed

            inspector_feed.sample("stage", "result", action=item.action, rendered=int(rendered))
        except Exception:
            # A monitor must never stop local playback.
            pass

    def dispatch(self, lane: str, name: str | None, seq: int, pet: bool, length: float, opid: int = 0) -> int:
        self.finish(lane)
        if name not in ACTIONS and not opid:
            return 0
        self.next_ticket += 1
        item = Pending(self.next_ticket, ACTIONS.index(name) if name in ACTIONS else -1,
                       seq, "pet" if pet else "panel", time.monotonic() + max(0, length) + 0.35, opid)
        self.pending[lane] = item
        if length <= 0 or name == "still":
            self.finish(lane)
            return 0
        return item.ticket

    def expire(self) -> None:
        now = time.monotonic()
        for lane, item in list(self.pending.items()):
            if item.deadline < now:
                self.finish(lane)

    def acknowledge(self, row: dict) -> bool:
        self.expire()
        if any(type(row.get(k)) is not int for k in ("frame", "receipt", "seq")) or row["frame"] <= 0:
            return False
        observed = {}
        if row.keys() & {"frames", "xmin", "xmax"}:
            n, low, high = (row.get(k) for k in ("frames", "xmin", "xmax"))
            if (type(n) is not int or not 1 <= n <= min(8, row["frame"])
                    or type(low) not in (int, float) or type(high) not in (int, float)
                    or not -180 <= low <= high <= 180 or (n == 1 and low != high)):
                return False
            observed = dict(frames=n, xmin=low, xmax=high)
        for lane, item in list(self.pending.items()):
            if (item.ticket == row["receipt"] and item.surface == row.get("view") and item.seq == row["seq"]):
                self.finish(lane, True, observed)
                return True
        return False

    def replace_packet(self, seq: int, keep_motion: bool) -> int:
        # A new mouth envelope may keep the very same unfinished motion.
        motion = self.pending.pop("motion", None) if keep_motion else None
        self.clear()
        if motion is None:
            return 0
        self.pending["motion"] = replace(motion, seq=seq)
        return motion.ticket

    def clear(self) -> None:
        for lane in list(self.pending):
            self.finish(lane)
