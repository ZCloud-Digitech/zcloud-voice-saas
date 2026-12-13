"""Pipecat processors for the demo: per-turn grounding + mood, and latency probing."""

from __future__ import annotations

import time

from pipecat.frames.frames import (
    Frame,
    InterruptionFrame,
    LLMContextFrame,
    LLMTextFrame,
)
from pipecat.processors.frame_processor import FrameDirection, FrameProcessor

from api.hq.demo import prompt
from api.hq.demo.mood import detect_mood
from api.hq.demo.session import LiveDemo
from api.services.security.prompt_guard import wrap_untrusted


def _last_user_text(messages: list) -> str:
    for message in reversed(messages):
        if isinstance(message, dict) and message.get("role") == "user":
            content = message.get("content")
            if isinstance(content, str):
                return content
            if isinstance(content, list):
                return " ".join(
                    p.get("text", "") for p in content if isinstance(p, dict)
                )
    return ""


class DemoTurnProcessor(FrameProcessor):
    """Before the LLM: pick the caller's mood, fetch only matching knowledge chunks from Redis,
    and rebuild the system message so every answer is grounded. Nothing is persisted."""

    def __init__(
        self, demo: LiveDemo, persona: str, language: str = "English", **kwargs
    ):
        super().__init__(**kwargs)
        self.demo, self.persona, self.language = demo, persona, language
        self.turn_started: float | None = None
        self._pending_user_text = ""
        self._interrupted = False

    async def process_frame(self, frame: Frame, direction: FrameDirection):
        await super().process_frame(frame, direction)
        if isinstance(frame, InterruptionFrame):
            self._interrupted = True
        if (
            isinstance(frame, LLMContextFrame)
            and direction == FrameDirection.DOWNSTREAM
        ):
            await self._ground(frame)
        await self.push_frame(frame, direction)

    async def _ground(self, frame: LLMContextFrame) -> None:
        context = frame.context
        messages = [
            m
            for m in context.messages
            if not (isinstance(m, dict) and m.get("role") == "system")
        ]
        user_text = _last_user_text(messages)
        mood = detect_mood(user_text)
        chunks = await self.demo.store.retrieve(self.demo.session_id, user_text)
        system = (
            prompt.build_system_prompt(self.persona, self.language)
            + "\n\n"
            + prompt.build_turn_context(chunks, mood)
        )
        for index in range(
            len(messages) - 1, -1, -1
        ):  # sandbox what the caller just said
            message = messages[index]
            if isinstance(message, dict) and message.get("role") == "user":
                if isinstance(message.get("content"), str) and user_text:
                    messages[index] = {
                        **message,
                        "content": wrap_untrusted(user_text, "caller"),
                    }
                break
        context.set_messages([{"role": "system", "content": system}, *messages])
        self.demo.mood, self.demo.grounded_last = mood, bool(chunks)
        self._pending_user_text = user_text
        self.turn_started = time.monotonic()
        await self.demo.publish_telemetry()

    def finish_turn(self, latency_ms: int) -> None:
        self.demo.patterns.record_turn(
            user_text=self._pending_user_text,
            response_latency_ms=latency_ms,
            mood=self.demo.mood,
            grounded=self.demo.grounded_last,
            interrupted=self._interrupted,
            recovered=self._interrupted,
        )
        self._pending_user_text, self._interrupted = "", False


class DemoLatencyProbe(FrameProcessor):
    """After the LLM: time to first token for each turn, reported to the turn processor."""

    def __init__(self, turns: DemoTurnProcessor, **kwargs):
        super().__init__(**kwargs)
        self.turns = turns

    async def process_frame(self, frame: Frame, direction: FrameDirection):
        await super().process_frame(frame, direction)
        if isinstance(frame, LLMTextFrame) and self.turns.turn_started is not None:
            self.turns.finish_turn(
                int((time.monotonic() - self.turns.turn_started) * 1000)
            )
            self.turns.turn_started = None
        await self.push_frame(frame, direction)
