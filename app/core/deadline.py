"""A simple cooperative time limit for one document.

The limit is checked between pages and between steps. It cannot interrupt a
single call that is already running (for example one very slow page), so a
single slow step can still run until it finishes or hits its own timeout.
"""
from __future__ import annotations

import time
from typing import Callable

from app.core.errors import ProcessingTimeout


class Deadline:
    def __init__(self, seconds: float, clock: Callable[[], float] = time.monotonic):
        self.seconds = seconds
        self._clock = clock
        self._end = clock() + seconds

    def remaining(self) -> float:
        return max(0.0, self._end - self._clock())

    def expired(self) -> bool:
        return self._clock() >= self._end

    def check(self, step: str) -> None:
        if self.expired():
            raise ProcessingTimeout(
                f"Processing exceeded the time limit of {self.seconds:g} seconds "
                f"(stopped before: {step})."
            )
