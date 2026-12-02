"""Tenant locale helpers: country, time zone, dial code, emergency numbers, live clock.

Everything the agent says about these comes from the calling tenant's profile.
The only fallbacks are the India defaults (``+91``, ``Asia/Kolkata``, ``112``/``108``);
no US numbers or invented phone numbers are ever produced.
"""

from __future__ import annotations

import datetime as _dt
from typing import Any, Mapping, Optional

DEFAULT_COUNTRY = "IN"
DEFAULT_TIMEZONE = "Asia/Kolkata"
DEFAULT_DIAL_CODE = "+91"
DEFAULT_EMERGENCY_NUMBERS = "112 (ambulance 108)"
FRONT_DESK = "the clinic front desk"

_IST = _dt.timezone(_dt.timedelta(hours=5, minutes=30), "IST")


def _profile(profile: Optional[Mapping[str, Any]]) -> Mapping[str, Any]:
    return profile if isinstance(profile, Mapping) else {}


def clinic_contact(profile: Optional[Mapping[str, Any]]) -> str:
    """The tenant's own phone number, or a neutral phrase. Never a made-up number."""
    phone = _profile(profile).get("phone")
    return str(phone).strip() if phone and str(phone).strip() else FRONT_DESK


def emergency_numbers(profile: Optional[Mapping[str, Any]]) -> str:
    value = _profile(profile).get("emergencyNumbers")
    return str(value).strip() if value and str(value).strip() else DEFAULT_EMERGENCY_NUMBERS


def emergency_instruction(profile: Optional[Mapping[str, Any]]) -> str:
    custom = _profile(profile).get("emergencyInstruction")
    if custom and str(custom).strip():
        return str(custom).strip()
    return (
        "If this is a life-threatening medical emergency, please hang up immediately and call "
        f"{emergency_numbers(profile)} or go to the nearest emergency room."
    )


def dial_code(profile: Optional[Mapping[str, Any]]) -> str:
    value = _profile(profile).get("dialCode")
    return str(value).strip() if value and str(value).strip() else DEFAULT_DIAL_CODE


def timezone_name(profile: Optional[Mapping[str, Any]]) -> str:
    value = _profile(profile).get("timezone")
    return str(value).strip() if value and str(value).strip() else DEFAULT_TIMEZONE


def resolve_timezone(name: Optional[str]) -> tuple[_dt.tzinfo, str]:
    """Returns (tzinfo, label). Falls back to IST, then UTC, if the zone is unknown."""
    from zoneinfo import ZoneInfo

    for candidate in (name, DEFAULT_TIMEZONE):
        if not candidate:
            continue
        try:
            return ZoneInfo(candidate), candidate
        except Exception:  # unknown zone or tzdata missing
            continue
    return _IST, DEFAULT_TIMEZONE


def current_datetime_text(tz_name: Optional[str], now: Optional[_dt.datetime] = None) -> str:
    """Human-readable live date/time in the tenant's zone, e.g.
    ``Wednesday, 02 December 2026, 05:54 PM (Asia/Kolkata)``."""
    tz, label = resolve_timezone(tz_name)
    moment = (now or _dt.datetime.now(_dt.timezone.utc)).astimezone(tz)
    return f"{moment.strftime('%A, %d %B %Y, %I:%M %p')} ({label})"


def normalize_phone(phone_str: str, code: str = DEFAULT_DIAL_CODE) -> str:
    """Normalises a phone string to E.164-ish form, adding the tenant dial code to bare national numbers."""
    import re

    cleaned = re.sub(r"[^\d+]", "", (phone_str or "").strip())
    if not cleaned or cleaned.startswith("+"):
        return cleaned
    digits = code.lstrip("+")
    if len(cleaned) == 10:
        return f"{code}{cleaned}"
    if len(cleaned) == 11 and cleaned.startswith("0"):
        return f"{code}{cleaned[1:]}"
    if cleaned.startswith(digits) and len(cleaned) >= len(digits) + 8:
        return f"+{cleaned}"
    return cleaned
