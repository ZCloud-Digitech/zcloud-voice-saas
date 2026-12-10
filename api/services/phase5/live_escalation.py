"""Live mid-call AI-to-human warm transfer.

Bridges the Phase 5 escalation evaluator into an active call: on a trigger the agent speaks a handoff
line, the Root-Cause Brief goes out (webhook / WhatsApp / dashboard / FCM) and the carrier dials the
client's human number into the call. All collaborators are injected so the logic is unit-testable.
"""

from __future__ import annotations

import time
import uuid
from typing import Any, Awaitable, Callable

from loguru import logger

from api.db import db_client
from api.hq.demo.mood import detect_mood
from api.services.phase5 import escalation

HANDOFF_LINE = "I understand. Let me connect you with a member of our team right away. Please stay on the line."
NO_AGENT_LINE = "I'm sorry, I couldn't reach a team member just now. I've flagged this and someone will call you back shortly."
TRANSFER_TIMEOUT = 30


class LiveEscalation:
    """One per call. ``on_user_text`` is cheap and fires at most one transfer per call."""

    def __init__(self, *, organization_id: int, workflow_run_id: int | None, call_id: str,
                 caller_name: str | None, caller_number: str | None,
                 speak: Callable[[str], Awaitable[None]],
                 end_call: Callable[[], Awaitable[None]],
                 get_provider: Callable[[], Awaitable[Any]],
                 settings: dict | None = None,
                 transcript_summary: Callable[[], str] | None = None):
        self.org, self.run_id, self.call_id = organization_id, workflow_run_id, call_id
        self.caller_name, self.caller_number = caller_name, caller_number
        self._speak, self._end_call, self._get_provider = speak, end_call, get_provider
        self._settings = settings
        self._summary = transcript_summary or (lambda: "")
        self.fired = False
        self._last_text = ""

    async def _load(self) -> dict:
        if self._settings is None:
            self._settings = escalation.merge_settings(
                await db_client.get_configuration_value(self.org, escalation.CONFIG_KEY))
        return self._settings

    async def on_user_text(self, text: str) -> dict[str, Any] | None:
        """Evaluate one caller turn. Returns the escalation result when a handoff was started."""
        if self.fired or not text or not text.strip():
            return None
        settings = await self._load()
        mood = detect_mood(text)
        trigger = escalation.detect_trigger(settings, transcript_text=text, mood=mood)
        if not trigger:
            return None
        self.fired = True  # set before any await below so concurrent turns cannot double-transfer
        return await self._handoff(settings, trigger, text, mood)

    async def _handoff(self, settings: dict, trigger: str, text: str, mood: str) -> dict[str, Any]:
        number = settings.get("human_number") or ""
        try:
            await self._speak(HANDOFF_LINE if number else NO_AGENT_LINE)
        except Exception:  # noqa: BLE001 - speech failure must not block the brief or transfer
            logger.exception("live escalation: handoff line failed")
        brief = escalation.build_brief(
            caller_name=self.caller_name, caller_number=self.caller_number, mood=mood,
            issue_summary=(self._summary() or text)[:500], attempted_resolution="AI agent attempted to help",
            trigger=trigger)
        try:
            row = await escalation.escalate(self.org, workflow_run_id=self.run_id, trigger=trigger,
                                            brief=brief, settings=settings)
        except Exception:  # noqa: BLE001 - brief delivery is best-effort; the transfer still proceeds
            logger.exception("live escalation: brief delivery failed")
            row = {}
        result: dict[str, Any] = {"escalated": True, "trigger": trigger, "transferred": False, "escalation": row}
        if not number:
            return result
        try:
            result["transferred"] = await self._transfer(number)
        except Exception:  # noqa: BLE001
            logger.exception("live escalation: carrier transfer failed")
        if not result["transferred"]:
            try:
                await self._speak(NO_AGENT_LINE)
            except Exception:  # noqa: BLE001
                logger.exception("live escalation: fallback line failed")
        return result

    async def _transfer(self, number: str) -> bool:
        from api.services.telephony.call_transfer_manager import get_call_transfer_manager
        from api.services.telephony.transfer_event_protocol import TransferContext, TransferEventType

        provider = await self._get_provider()
        if not provider.supports_transfers():
            logger.warning("live escalation: provider has no transfer support")
            return False
        manager = await get_call_transfer_manager()
        transfer_id = str(uuid.uuid4())
        conference = f"transfer-{transfer_id}"
        await manager.store_transfer_context(TransferContext(
            transfer_id=transfer_id, call_sid=None, target_number=number, tool_uuid="live-escalation",
            original_call_sid=self.call_id, conference_name=conference, initiated_at=time.time(),
            workflow_run_id=self.run_id))
        res = await provider.transfer_call(destination=number, transfer_id=transfer_id,
                                           conference_name=conference, timeout=TRANSFER_TIMEOUT)
        logger.info("live escalation: transfer dialing {}", res.get("call_sid"))
        event = await manager.wait_for_transfer_completion(transfer_id, TRANSFER_TIMEOUT)
        if event and event.type == TransferEventType.DESTINATION_ANSWERED:
            await self._end_call()  # the provider strategy completes the bridge as the final leg
            return True
        return False
