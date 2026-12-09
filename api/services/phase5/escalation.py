"""AI-to-human escalation: trigger rules, Root-Cause Brief, multi-channel delivery."""

from __future__ import annotations

from typing import Any

from loguru import logger

from api.auth_phone import whatsapp
from api.db import db_client
from api.services.phase5 import firebase_adapter, webhooks

CONFIG_KEY = "HUMAN_ESCALATION"
ANGRY_MOODS = {"angry", "frustrated", "irritated", "upset"}
HUMAN_PHRASES = ("speak to a human", "talk to a human", "real person", "human agent", "talk to someone",
                 "speak to someone", "manager", "agent please")

DEFAULTS: dict[str, Any] = {
    "enabled": False, "human_number": "", "notify_whatsapp_number": "", "fcm_token": "",
    "triggers": {"caller_requests_human": True, "angry_mood": True, "keywords": []},
}


def merge_settings(stored: dict | None) -> dict[str, Any]:
    s = {**DEFAULTS, **(stored or {})}
    s["triggers"] = {**DEFAULTS["triggers"], **((stored or {}).get("triggers") or {})}
    return s


def detect_trigger(settings: dict, *, transcript_text: str = "", mood: str = "") -> str | None:
    if not settings.get("enabled"):
        return None
    t = settings["triggers"]
    text = (transcript_text or "").lower()
    for kw in t.get("keywords") or []:
        if kw and kw.lower() in text:
            return "keyword"
    if t.get("caller_requests_human") and any(p in text for p in HUMAN_PHRASES):
        return "caller_requested_human"
    if t.get("angry_mood") and (mood or "").lower() in ANGRY_MOODS:
        return "angry_mood"
    return None


def build_brief(*, caller_name: str | None, caller_number: str | None, mood: str | None,
                issue_summary: str, attempted_resolution: str, trigger: str) -> dict[str, Any]:
    return {"caller_name": caller_name or "Unknown caller", "caller_number": caller_number or "",
            "mood": mood or "unknown", "issue_summary": issue_summary,
            "attempted_resolution": attempted_resolution, "trigger": trigger}


def brief_text(b: dict) -> str:
    return (f"Human takeover needed ({b['trigger']})\nCaller: {b['caller_name']} {b['caller_number']}\n"
            f"Mood: {b['mood']}\nIssue: {b['issue_summary']}\nTried: {b['attempted_resolution']}")


async def escalate(organization_id: int, *, workflow_run_id: int | None, trigger: str, brief: dict,
                   settings: dict | None = None) -> dict[str, Any]:
    """Deliver the brief everywhere configured and record a dashboard alert. Never raises on delivery errors."""
    if settings is None:
        settings = merge_settings(await db_client.get_configuration_value(organization_id, CONFIG_KEY))
    delivery: dict[str, bool] = {"dashboard": True, "webhook": False, "whatsapp": False, "push": False}
    delivery["webhook"] = (await webhooks.dispatch_event(
        organization_id, "human.escalated", {"workflow_run_id": workflow_run_id, "brief": brief})) > 0
    if settings.get("notify_whatsapp_number"):
        try:
            await whatsapp.send_alert(settings["notify_whatsapp_number"], brief_text(brief))
            delivery["whatsapp"] = True
        except whatsapp.WhatsAppError as exc:
            logger.warning("Escalation WhatsApp failed: {}", exc)
    if settings.get("fcm_token"):
        delivery["push"] = await firebase_adapter.send_push(
            settings["fcm_token"], "Human takeover needed", f"{brief['caller_name']}: {brief['issue_summary']}"[:180],
            {"workflow_run_id": workflow_run_id or "", "trigger": trigger})
    row = await db_client.escalation_create(organization_id, workflow_run_id=workflow_run_id, trigger=trigger,
                                            brief=brief, delivery=delivery)
    return {**row, "transfer_to": settings.get("human_number") or None}
