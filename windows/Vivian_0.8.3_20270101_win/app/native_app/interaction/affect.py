"""Process-local, current observations only. Consumers never run on capture threads."""
from copy import deepcopy
from itertools import count
from math import exp
import threading
import time

from .affect_model import TTL, Signal, expression, fuse, text_point

_changed = threading.Condition()
_subscribers = {}
_ids = count(1)
_sources = {}
_active = {}
_row = {}
_cutoff = 0.
_worker = None
_version = _delivered = _revision = _last_stop = _announced = 0


def _announce_locked(version, row):
    """Queue a signal before a synchronous draft or async listener can use it."""
    global _announced
    if version <= _announced:
        return
    previous, _announced = _announced, version
    try:
        from native_app.inspector_feed import sample

        # Only the non-blocking numeric queue lives here. No callbacks or IPC.
        if previous < _last_stop < version:
            sample("affect", "stopped")
        sample("affect", "update" if row else "stopped", **deepcopy(row))
    except Exception:
        pass  # Optional inspector unavailable.


def _notify():
    global _worker, _delivered
    while True:
        with _changed:
            now = time.monotonic()
            _expire(now)
            if _version == _delivered:
                if not _active:
                    _worker = None
                    return
                deadline = min(at + TTL[b] for b, (at, _) in _active.items())
                _changed.wait(max(.001, deadline - now))
                continue
            # Coalesce updates but retain the boundary between successive scenes.
            version = _last_stop if _last_stop > _delivered else _version
            _delivered = version
            row = {} if version == _last_stop else _row
            _announce_locked(version, row)
            receivers = [k for k, (since, _) in _subscribers.items() if since < version]
        for key in receivers:
            with _changed:
                if row and version != _version:
                    break
                if key not in _subscribers:
                    continue
                callback = _subscribers[key][1]
            try:
                callback(deepcopy(row))
            except Exception:
                continue  # An unloading consumer cannot take down capture.
            finally:
                del callback


def _refresh(now):
    global _row, _version, _worker, _last_stop
    if not _active and not _row:
        return
    _row = fuse(_active, now, next(_ids)) if _active else {}
    _version += 1
    if not _row:
        _last_stop = _version
    if _worker is None:
        _worker = threading.Thread(target=_notify, daemon=True, name="expression-updates")
        _worker.start()
    _changed.notify()


def _expire(now):
    expired = [b for b, (at, _) in _active.items() if now >= at + TTL[b]]
    if expired:
        for b in expired:
            del _active[b]
        _refresh(now)


def _put(bit, value, at):
    now = time.monotonic()
    _expire(now)
    if at < _cutoff:
        return
    previous = _active.get(bit)
    if previous and at < previous[0]:
        return
    if value is None or not value.valid(bit) or not 0 <= now - at < TTL[bit]:
        if _active.pop(bit, None) is None:
            return
    else:
        if previous and bit != 1:
            dt = at - previous[0]
            if dt < .10:
                return
            alpha = 1 - exp(-dt / .18)
            old = previous[1]
            v = None if bit == 2 else old.valence + alpha * (value.valence - old.valence)
            value = Signal(v, old.arousal + alpha * (value.arousal - old.arousal), value.quality)
        _active[bit] = at, value
    _refresh(now)


class Source:
    """A replaced capture session cannot erase or update its successor."""
    def __init__(self, bit):
        if bit not in (2, 4):
            raise ValueError("invalid stream")
        self.bit = bit
        with _changed:
            self.window = _cutoff
            _sources[bit] = self
            _put(bit, None, time.monotonic())

    def put(self, value, at=None):
        with _changed:
            if _sources.get(self.bit) is self:
                _put(self.bit, value, time.monotonic() if at is None else at)

    def close(self):
        with _changed:
            if _sources.get(self.bit) is self:
                del _sources[self.bit]
                _put(self.bit, None, time.monotonic())


def latest():
    with _changed:
        _expire(time.monotonic())
        _announce_locked(_version, _row)
        return deepcopy(_row)


def subscribe(callback):
    key = object()
    with _changed:
        _subscribers[key] = _version, callback

    def cancel():
        with _changed:
            _subscribers.pop(key, None)

    return cancel


def text_revision(clear=True):
    global _revision
    with _changed:
        _revision += 1
        if clear:
            _put(1, None, time.monotonic())
        return _revision


def publish_text(ticket, value):
    with _changed:
        if ticket != _revision:
            return {}
        _put(1, value, time.monotonic())
        return latest()


def observe_text(text: str) -> dict:
    """Synchronous standalone entry point. Call on a background thread."""
    ticket = text_revision(clear=not text.strip())
    if not text.strip():
        return latest()
    return publish_text(ticket, expression(text_point(text)))


def clear_devices():
    """Conversation switch. A newly typed revision may have arrived meanwhile."""
    global _cutoff
    with _changed:
        _cutoff = time.monotonic()
        for source in _sources.values():
            source.window = _cutoff
        if 2 in _active or 4 in _active:
            _active.pop(2, None)
            _active.pop(4, None)
            _refresh(_cutoff)


def reset():
    global _revision
    with _changed:
        _revision += 1
        _active.pop(1, None)
        clear_devices()
        if not _active:
            _refresh(time.monotonic())
