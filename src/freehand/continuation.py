"""An opt-in tool on interactive hosts. It never edits the system prompt or a provider's transcript."""
from __future__ import annotations

import json
import threading
import time
from pathlib import Path
from typing import Any, Callable

from freehand import session
from freehand.deferred import DeferredTurn
from freehand.runtime import osutil

SPEC = {
    "type": "function",
    "name": "queue_continuation",
    "description": (
        "Queue your next turn after your final answer. Useful for multi-stage projects. "
        "The next objective arrives as user input labeled 'Agent Continuation:', not new user approval."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "next_step": {"type": "string", "maxLength": 4000,
                          "description": "The next objective. Omit to follow your recommendations."},
        },
        "additionalProperties": False,
    },
}
DEFAULT_STEP = "Please continue with your recommended next steps."


class Continuation:
    spec = SPEC

    def __init__(self, directory: Path, config: dict[str, Any], slot: DeferredTurn, lock: threading.RLock) -> None:
        self.path = directory / "config.json"
        self.config, self.slot, self.lock = config, slot, lock
        raw = config.get("continuation", {})
        options = raw if isinstance(raw, dict) else {}
        self.limit = options.get("max_consecutive_turns", 0)
        self.delay = options.get("delay_s", 3)
        self.valid = (isinstance(raw, dict) and type(self.limit) is int and self.limit >= 0
                      and type(self.delay) in (int, float) and 0 <= self.delay <= threading.TIMEOUT_MAX)
        self.enabled = self.valid and options.get("enabled") is True

    @property
    def following(self) -> bool:
        return self.slot.consecutive > 0

    @property
    def available(self) -> bool:
        return self.enabled and (not self.limit or self.slot.consecutive < self.limit)

    def set_enabled(self, enabled: bool) -> None:
        if type(enabled) is not bool:
            raise ValueError("Continuation must be on or off.")
        if enabled and not self.valid:
            raise ValueError("Check continuation.max_consecutive_turns and continuation.delay_s in the session config.")
        with self.lock:
            if not enabled:
                self.enabled = False
                self.slot.clear()
            # A command affects this conversation, never the profile or a later /new.
            saved = json.loads(osutil.read_text(self.path))
            if not isinstance(saved, dict):
                raise ValueError("Session config must be a JSON object.")
            options = saved.get("continuation", {})
            saved["continuation"] = {**(options if isinstance(options, dict) else {}), "enabled": enabled}
            session._atomic_write_json(self.path, saved)
            self.config["continuation"] = saved["continuation"]
            self.enabled = enabled

    def state(self) -> dict[str, Any]:
        with self.lock:
            remaining = self.slot.remaining()
            return {"enabled": self.enabled, "max_consecutive_turns": self.limit if self.valid else None,
                    "delay_s": self.delay if self.valid else None,
                    "deadline": time.time() + remaining if remaining is not None else None}

    def __call__(self, args: dict[str, Any], check_cancel: Callable[[], None]) -> str:
        step = args.get("next_step", DEFAULT_STEP)
        if set(args) - {"next_step"} or not isinstance(step, str) or not step.strip() or len(step) > 4000:
            return "Expected an optional next_step of 1 to 4000 characters. Nothing queued."
        with self.lock:
            check_cancel()
            if not self.enabled:
                return "Continuation is off. Nothing queued."
            if not self.available:
                return "Continuation limit reached. Nothing queued."
            if not self.slot.queue("Agent Continuation: " + step.strip(), self.delay):
                return "A continuation is already queued. The original objective is unchanged."
            return "Queued for after your final answer."
