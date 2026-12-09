"""Tenant Z Cloud API keys (``zc_live_...``): issuance, validation against the active
subscription, and the managed provider pool a validated key routes through."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from api.db import db_client
from api.utils.api_key import is_zcloud_key

# Provider order for zero-downtime fallback. Vendor credentials stay server-side.
MANAGED_POOL: dict[str, list[str]] = {
    "llm": ["openai", "google", "groq"],
    "stt": ["deepgram", "sarvam"],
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
