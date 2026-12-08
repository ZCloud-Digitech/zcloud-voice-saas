"""Hard 120-second demo clock: polite wrap-up at 110s, forced hangup at 120s."""

from __future__ import annotations

import asyncio
import time
from typing import Awaitable, Callable

HARD_LIMIT_SECONDS = 120
WRAPUP_AT_SECONDS = 110
CARRIER_MAX_DURATION = HARD_LIMIT_SECONDS


def phase(elapsed: float) -> str:
    if elapsed >= HARD_LIMIT_SECONDS:
        return "hangup"
    if elapsed >= WRAPUP_AT_SECONDS:
        return "wrapup"
    return "live"


def remaining(elapsed: float) -> int:
    return max(0, int(HARD_LIMIT_SECONDS - elapsed + 0.999))


def format_countdown(seconds: int) -> str:
    return f"{seconds // 60:02d}:{seconds % 60:02d}"


class DemoClock:
    """Runs alongside the pipeline. ``on_wrapup`` speaks the closing line; ``on_hangup`` ends the
    call. Both fire exactly once, even if the pipeline stalls."""

    def __init__(self, on_wrapup: Callable[[], Awaitable[None]], on_hangup: Callable[[], Awaitable[None]],
                 *, sleep=asyncio.sleep, now=time.monotonic):
        self._wrapup, self._hangup, self._sleep, self._now = on_wrapup, on_hangup, sleep, now
        self.started = self._now()
        self.state = "live"

    def elapsed(self) -> float:
        return self._now() - self.started

    async def run(self) -> None:
        await self._sleep(max(0, WRAPUP_AT_SECONDS - self.elapsed()))
        self.state = "wrapup"
        try:
            await self._wrapup()
        finally:
            await self._sleep(max(0, HARD_LIMIT_SECONDS - self.elapsed()))
            self.state = "hangup"
            await self._hangup()
