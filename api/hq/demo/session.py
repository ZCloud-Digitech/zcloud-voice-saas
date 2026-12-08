"""Live demo session lifecycle: telemetry, 120s clock, and the zero-retention close-out."""

from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass, field
from typing import Any

from loguru import logger

from api.db import db_client
from api.hq.demo import clock
from api.hq.demo.analyzer import PatternAccumulator
from api.hq.demo.store import DemoStore



def voice_candidates(gender: str) -> list[str]:
    """Sarvam Bulbul v3 speakers to try in order for the chosen gender (automatic fallback)."""
    from api import constants

    raw = constants.DEMO_MALE_VOICES if gender == "male" else constants.DEMO_FEMALE_VOICES
    return [v.strip() for v in raw.split(",") if v.strip()]


@dataclass
class LiveDemo:
    session_id: str
    store: DemoStore
    voice_gender: str
    started: float = field(default_factory=time.monotonic)
    patterns: PatternAccumulator = field(init=False)
    mood: str = "neutral"
    grounded_last: bool = False
    ended: bool = False
    _clock_task: asyncio.Task | None = None

    def __post_init__(self) -> None:
        self.patterns = PatternAccumulator(self.voice_gender)

    def elapsed(self) -> float:
        return time.monotonic() - self.started

    async def publish_telemetry(self) -> None:
        elapsed = self.elapsed()
        await self.store.set_telemetry(self.session_id, {
            "remaining_seconds": clock.remaining(elapsed), "countdown": clock.format_countdown(clock.remaining(elapsed)),
            "mood": self.mood, "grounded": self.grounded_last, "phase": clock.phase(elapsed), "ended": self.ended,
        })

    async def end(self) -> dict[str, Any] | None:
        """Idempotent. Stores ONLY the anonymised pattern row, then purges every demo key."""
        if self.ended:
            return None
        self.ended = True
        if self._clock_task and not self._clock_task.done():
            self._clock_task.cancel()
        row = None
        try:
            row = self.patterns.finalize(self.elapsed())
            if row is not None:
                await db_client.demo_pattern_insert(row)
        except Exception:  # noqa: BLE001 - learning is best-effort; privacy purge below must still run
            logger.exception("could not store demo training pattern")
        finally:
            await self.store.purge(self.session_id)
            _live.pop(self.session_id, None)
        return row


_live: dict[str, LiveDemo] = {}


def start_live(session_id: str, store: DemoStore, voice_gender: str) -> LiveDemo:
    demo = LiveDemo(session_id, store, voice_gender)
    _live[session_id] = demo
    return demo


def get_live(session_id: str) -> LiveDemo | None:
    return _live.get(session_id)
