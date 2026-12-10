"""Pipecat processor that feeds final caller transcripts to the live escalation evaluator."""

from __future__ import annotations

import asyncio

from loguru import logger
from pipecat.frames.frames import Frame, TranscriptionFrame
from pipecat.processors.frame_processor import FrameDirection, FrameProcessor

from api.services.phase5.live_escalation import LiveEscalation


class LiveEscalationProcessor(FrameProcessor):
    """Pass-through: evaluation runs off the audio path so it can never add latency to a turn."""

    def __init__(self, live: LiveEscalation, **kwargs):
        super().__init__(**kwargs)
        self.live = live
        self._tasks: set[asyncio.Task] = set()

    async def process_frame(self, frame: Frame, direction: FrameDirection):
        await super().process_frame(frame, direction)
        if isinstance(frame, TranscriptionFrame) and direction == FrameDirection.DOWNSTREAM and not self.live.fired:
            task = asyncio.create_task(self._evaluate(frame.text))
            self._tasks.add(task)
            task.add_done_callback(self._tasks.discard)
        await self.push_frame(frame, direction)

    async def _evaluate(self, text: str) -> None:
        try:
            await self.live.on_user_text(text)
        except Exception:  # noqa: BLE001 - escalation must never break the call
            logger.exception("live escalation evaluation failed")
