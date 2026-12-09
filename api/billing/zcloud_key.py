"""Tenant Z Cloud API keys (``zc_live_...``): issuance, validation against the active
subscription, and the managed provider pool a validated key routes through."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from api.db import db_client
from api.utils.api_key import is_zcloud_key

# Provider order for zero-downtime fallback. Vendor credentials stay server-side.
MANAGED_POOL: dict[str, list[str]] = {
    "llm": ["google", "openai", "groq"],
    "stt": ["sarvam", "deepgram"],
    "tts": ["sarvam", "elevenlabs", "deepgram"],
}


async def issue_for_org(organization_id: int, *, rotate: bool = False) -> str | None:
    """Plain key if one was newly issued, else None (already active and not rotating)."""
    issued = await db_client.zcloud_key_issue(organization_id, rotate=rotate)
    return issued[1] if issued else None


async def key_status(organization_id: int) -> dict[str, Any]:
    row = await db_client.zcloud_key_get_active(organization_id)
    return {
        "has_key": row is not None,
        "key_prefix": row["key_prefix"] if row else None,
        "created_at": row["created_at"].isoformat() if row and row["created_at"] else None,
        "last_used_at": row["last_used_at"].isoformat() if row and row["last_used_at"] else None,
    }


async def validate_key(raw_key: str, *, organization_id: int | None = None) -> dict[str, Any]:
    """Return {valid, reason, organization_id, plan_name}. Never raises on a bad key."""
    if not is_zcloud_key(raw_key):
        return {"valid": False, "reason": "malformed_key"}
    row = await db_client.zcloud_key_lookup(raw_key)
    if not row:
        return {"valid": False, "reason": "unknown_key"}
    if organization_id is not None and row["organization_id"] != organization_id:
        return {"valid": False, "reason": "wrong_organization"}
    org = await db_client.billing_get_org(row["organization_id"])
    if not org or org["account_status"] != "ACTIVE":
        return {"valid": False, "reason": "subscription_inactive"}
    expires = org["plan_expires_at"]
    if expires and expires.replace(tzinfo=expires.tzinfo or UTC) < datetime.now(UTC):
        return {"valid": False, "reason": "subscription_expired"}
    return {
        "valid": True, "reason": None, "organization_id": row["organization_id"],
        "plan_name": org["plan_name"], "key_prefix": row["key_prefix"],
        "providers": MANAGED_POOL,
    }


def pick_provider(kind: str, unavailable: set[str] | None = None) -> str | None:
    """First provider in the managed pool that is not marked unavailable (fallback chain)."""
    for name in MANAGED_POOL.get(kind, []):
        if name not in (unavailable or set()):
            return name
    return None


# --- Managed routing: ZCLOUD_MANAGED orgs run on the server-side pool, no vendor keys needed ---
MANAGED_CONFIG_KEY = "ZCLOUD_MANAGED"

_LANGUAGES = {  # client-facing language -> (Sarvam TTS code, STT code)
    "tamil": ("ta-IN", "ta-IN"), "thanglish": ("ta-IN", "unknown"), "english": ("en-IN", "en-IN"),
    "hindi": ("hi-IN", "hi-IN"), "telugu": ("te-IN", "te-IN"), "kannada": ("kn-IN", "kn-IN"),
    "malayalam": ("ml-IN", "ml-IN"), "marathi": ("mr-IN", "mr-IN"), "bengali": ("bn-IN", "bn-IN"),
    "gujarati": ("gu-IN", "gu-IN"),
}
_TONE_TEMPERATURE = {"calm": 0.2, "professional": 0.1, "friendly": 0.4, "energetic": 0.6}


def _server_keys() -> dict[str, str]:
    import os

    from api import constants

    return {
        "google": constants.DEMO_LLM_API_KEY or os.getenv("GEMINI_API_KEY", ""),
        "openai": constants.FALLBACK_OPENAI_API_KEY,
        "sarvam": constants.DEMO_SARVAM_API_KEY or os.getenv("SARVAM_API_KEY", ""),
        "deepgram": constants.FALLBACK_DEEPGRAM_API_KEY,
    }


def build_managed_configuration(prefs: dict[str, Any], unavailable: set[str] | None = None):
    """Effective model configuration from the managed pool, primary -> fallback via pick_provider.

    A provider with no server-side key is treated as unavailable; ``unavailable`` lets a caller
    mark providers that failed at runtime so the next one in the pool is chosen."""
    from api import constants
    from api.schemas.ai_model_configuration import EffectiveAIModelConfiguration
    from api.services.configuration.registry import (
        DeepgramSTTConfiguration, DeepgramTTSConfiguration, GoogleLLMService,
        OpenAILLMService, SarvamSTTConfiguration, SarvamTTSConfiguration,
    )

    keys = _server_keys()
    down = set(unavailable or ()) | {p for pool in MANAGED_POOL.values() for p in pool if not keys.get(p)}
    lang = str(prefs.get("language") or "english").strip().lower()
    tts_lang, stt_lang = _LANGUAGES.get(lang, ("en-IN", "unknown"))
    male = prefs.get("voice_gender") == "male"
    voices = (constants.DEMO_MALE_VOICES if male else constants.DEMO_FEMALE_VOICES).split(",")
    voice = voices[0].strip() or ("shubh" if male else "simran")
    temp = _TONE_TEMPERATURE.get(str(prefs.get("tone") or "").lower(), 0.1)

    llm_p, stt_p, tts_p = (pick_provider(k, down) for k in ("llm", "stt", "tts"))
    llm = stt = tts = None
    if llm_p == "google":
        llm = GoogleLLMService(api_key=keys["google"], model=constants.DEMO_LLM_MODEL, temperature=temp)
    elif llm_p == "openai":
        llm = OpenAILLMService(api_key=keys["openai"], model=constants.FALLBACK_OPENAI_MODEL, temperature=temp)
    if stt_p == "sarvam":
        stt = SarvamSTTConfiguration(api_key=keys["sarvam"], language=stt_lang)
    elif stt_p == "deepgram":
        stt = DeepgramSTTConfiguration(api_key=keys["deepgram"])
    if tts_p == "sarvam":
        tts = SarvamTTSConfiguration(
            api_key=keys["sarvam"], voice=voice, language=tts_lang, speed=float(prefs.get("speed") or 1.0))
    elif tts_p == "deepgram":
        tts = DeepgramTTSConfiguration(api_key=keys["deepgram"])
    return EffectiveAIModelConfiguration(llm=llm, stt=stt, tts=tts)


async def managed_configuration_for_org(organization_id: int, unavailable: set[str] | None = None):
    """None unless the org activated ZCLOUD_MANAGED and its subscription is active."""
    row = await db_client.get_configuration(organization_id, MANAGED_CONFIG_KEY)
    prefs = getattr(row, "value", None) if row else None
    if not isinstance(prefs, dict) or not prefs.get("enabled"):
        return None
    org = await db_client.billing_get_org(organization_id)
    if not org or org["account_status"] != "ACTIVE":
        return None
    expires = org["plan_expires_at"]
    if expires and expires.replace(tzinfo=expires.tzinfo or UTC) < datetime.now(UTC):
        return None
    return build_managed_configuration(prefs, unavailable)
