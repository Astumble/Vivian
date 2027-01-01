"""Own the boundary between the editable field and one submitted, local response."""

from collections import deque
from collections.abc import Callable
from threading import Timer, current_thread
import time

from native_app.interaction.attention import Drafts, Intent
from vivian_agent.application.memory_policy import classify


class Inputs:
    def __init__(self, publish: Callable[[str], None], model: Intent) -> None:
        # One classifier, one revision lock and one affect publication for a promoted draft.
        self.publish = publish
        self.engine = Drafts(self._deliver, model)
        self.model = model
        self.semantic = True
        self.paused = False
        self.submissions = False
        self.context = None
        self.turn = ""
        self.recent = deque(maxlen=64)
        self.preview = None
        self.sending_until = 0.
        self.protected_until = 0.
        self.waiting = ""
        self.timer = None

    @property
    def revision(self) -> int:
        return self.engine.revision

    @property
    def until(self) -> float:
        return self.engine.until

    def close(self) -> None:
        with self.engine.changed:
            self._discard()
        self.engine.close()

    def _discard(self) -> None:
        if self.timer:
            self.timer.cancel()
            self.timer = None
        self.waiting = ""

    def _deliver(self, tag: str) -> None:
        # Drafts calls back under its revision lock. Reserve the initial native draw
        # window, then release only the latest edit, even if no renderer is present.
        self.publish(tag)
        if tag and tag != "typing":
            self.protected_until = time.monotonic() + .35
            if self.waiting:
                self._defer(self.waiting, .35)

    def _defer(self, text: str, delay: float) -> None:
        self._discard()
        self.waiting = text[-192:]
        self.timer = Timer(delay, self._resume)
        self.timer.daemon = True
        self.timer.start()

    def _resume(self) -> None:
        with self.engine.changed:
            if self.timer is current_thread():
                text = self.waiting
                self._discard()
                self.change("text", text)

    def switch(self, note: str) -> None:
        with self.engine.changed:
            self.context = hash(note) if note else 0
            self.change("clear")

    def sending(self) -> None:
        # The composer emits agent-running immediately before it empties the field.
        # This signal contains no text and never grants permission to start inference.
        with self.engine.changed:
            if self.preview is not None:
                self.sending_until = min(self.until, time.monotonic() + .5)

    def empty(self) -> None:
        with self.engine.changed:
            self._discard()
            now = time.monotonic()
            if self.turn and self.until > now:
                return
            if self.sending_until > now:
                self.sending_until = 0.
                return
            self.change("clear")

    def change(self, action: str, text: str = "") -> None:
        with self.engine.changed:
            self._discard()
            if action != "clear":
                if not self.semantic or self.paused or self.engine.closed:
                    return
                if action == "text" and (not text.strip() or classify(text) != 1):
                    if self.turn:
                        return
                    action, text = "clear", ""
                now = time.monotonic()
                if self.turn and self.until > now:
                    if action == "typing" or (action == "text" and hash(text.strip()) == self.preview):
                        return
                    delay = (self.protected_until or self.until) - now
                    if action == "text" and delay > 0:
                        self._defer(text, delay)
                        return
            self.turn = ""
            self.sending_until = 0.
            self.protected_until = 0.
            # An ephemeral equality check only. Never publish or persist this value.
            self.preview = hash(text.strip()) if action == "text" else None
            self.engine.change(action, text)

    def submit(self, text: str, turn: str, note: str | None) -> bool:
        with self.engine.changed:
            if (self.engine.closed or not (self.semantic or self.submissions)
                    or (turn and turn in self.recent)
                    or (note is not None and self.context is not None and self.context != hash(note))):
                return False
            if turn:
                self.recent.append(turn)
            self._discard()
            if not text.strip() or classify(text) != 1:
                if not self.turn and self.until > time.monotonic():
                    self.change("clear")
                return False
            suffix = text.strip()[-192:]
            key = hash(suffix)
            promote = not self.turn and self.preview == key and self.until > time.monotonic()
            self.turn, self.preview, self.sending_until = turn or "<submission>", key, 0.
            if not promote:
                self.protected_until = 0.
                self.engine.change("text", suffix)
            return True
