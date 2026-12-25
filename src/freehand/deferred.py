"""One in-memory follow-up for the session worker, never the current model call's steering inbox."""
from __future__ import annotations

import threading
import time
from typing import Callable


class DeferredTurn:
    """A session-local slot for an automatic follow-up, separate from human messages.

    Use host.after_turn.queue(text, delay_s) during a turn. The worker calls take() only after a successful
    reply and its post-turn work. The delay begins then, not at enqueue time. No timer runs outside the worker.
    Input, interruption or failure clears the slot and chain count; neither survives closing the session.
    """

    def __init__(self, lock: threading.RLock) -> None:
        # Share the host's lock so handing off to a new turn and going idle are atomic with incoming input.
        self._wake = threading.Condition(lock)
        self._pending: tuple[str, float] | None = None
        self._deadline: float | None = None
        self.consecutive = 0

    def queue(self, text: str, delay_s: float = 0) -> bool:
        with self._wake:
            if self._pending is not None or not text.strip() or not 0 <= delay_s <= threading.TIMEOUT_MAX:
                return False
            self._pending = (text, delay_s)
            return True

    def clear(self) -> None:
        with self._wake:
            self._pending = self._deadline = None
            self.consecutive = 0
            self._wake.notify_all()

    def remaining(self) -> float | None:
        """Seconds until handoff, or None while still working on the original answer."""
        with self._wake:
            return None if self._deadline is None else max(0.0, self._deadline - time.monotonic())

    def take(self, on_wait: Callable[[], None] | None = None) -> str | None:
        with self._wake:
            pending = self._pending
            if pending is None:
                return None
            text, delay = pending
            if delay > 0:
                self._deadline = time.monotonic() + delay
                if on_wait:
                    on_wait()
                # Release even the worker's outer lock while waiting. A stop or real input wakes us immediately.
                if self._wake.wait_for(lambda: self._pending is not pending, self.remaining()):
                    return None
            self._pending = self._deadline = None
            self.consecutive += 1
            return text
