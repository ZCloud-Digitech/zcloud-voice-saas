"""Phone-number + WhatsApp OTP rules: normalisation, issuing, verifying (single use, rate limited)."""

from __future__ import annotations

import hashlib
import hmac
import re
import secrets
from datetime import UTC, datetime, timedelta

from loguru import logger

from api import constants
from api.auth_phone import whatsapp
from api.services.phase5 import firebase_adapter
from api.db import db_client

OTP_TTL = timedelta(minutes=10)
RESEND_COOLDOWN = timedelta(seconds=60)
HOURLY_LIMIT = 5
MAX_ATTEMPTS = 5
PURPOSES = ("LOGIN", "RESET", "LINK")

_E164 = re.compile(r"^\+[1-9]\d{7,14}$")

NOT_CONFIGURED = "WhatsApp sign-in is not configured on this server."
GENERIC_SENT = "If this number is registered, a code has been sent on WhatsApp."


class PhoneAuthError(Exception):
    def __init__(self, message: str, status_code: int = 400):
        super().__init__(message)
        self.message = message
        self.status_code = status_code


def normalize_phone(raw: str) -> str:
    """E.164 with a leading +. Requires the country code (spaces, dashes and brackets are ignored)."""
    cleaned = re.sub(r"[\s\-().]", "", raw or "")
    if cleaned.startswith("00"):
        cleaned = "+" + cleaned[2:]
    if not _E164.match(cleaned):
        raise PhoneAuthError("Enter the phone number with country code, e.g. +919876543210")
    return cleaned


def _hash_code(phone: str, purpose: str, code: str) -> str:
    return hmac.new(constants.OSS_JWT_SECRET.encode(), f"{phone}|{purpose}|{code}".encode(), hashlib.sha256).hexdigest()


async def _deliver_code(phone: str, code: str) -> bool:
    """WhatsApp first; Firebase SMS fallback when WhatsApp is not configured or fails."""
    if whatsapp.is_configured():
        try:
            await whatsapp.send_otp(phone, code)
            return True
        except whatsapp.WhatsAppError as exc:
            logger.warning("WhatsApp OTP delivery failed: {}", exc)
    return await firebase_adapter.send_sms_otp(phone, code)


async def request_otp(phone_raw: str, purpose: str, *, user_id: int | None = None) -> str:
    """Issue and send a code. Returns the message to show the user (always truthful about what happened)."""
    if purpose not in PURPOSES:
        raise PhoneAuthError("Unknown purpose")
    if not whatsapp.is_configured() and not firebase_adapter.sms_enabled():
        raise PhoneAuthError(NOT_CONFIGURED, 503)
    phone = normalize_phone(phone_raw)
    now = datetime.now(UTC)

    owner = await db_client.otp_get_user_by_phone(phone)
    if purpose == "LINK":
        if user_id is None:
            raise PhoneAuthError("Sign in first", 401)
        if owner and owner["id"] != user_id:
            raise PhoneAuthError("This number is already linked to another account", 409)
        target_user = user_id
    else:
        if owner is None:
            return GENERIC_SENT  # same answer for unknown numbers: no account probing
        target_user = owner["id"]

    last = await db_client.otp_latest_created_at(phone)
    if last and now - last < RESEND_COOLDOWN:
        raise PhoneAuthError("Please wait a minute before requesting another code", 429)
    if await db_client.otp_count_recent(phone, now - timedelta(hours=1)) >= HOURLY_LIMIT:
        raise PhoneAuthError("Too many codes requested. Try again later.", 429)

    code = f"{secrets.randbelow(10**6):06d}"
    otp_id = await db_client.otp_create(
        phone=phone, purpose=purpose, user_id=target_user, code_hash=_hash_code(phone, purpose, code),
        expires_at=now + OTP_TTL,
    )
    if not await _deliver_code(phone, code):
        await db_client.otp_discard(otp_id)
        raise PhoneAuthError("We could not send the verification code. Please try again or use e-mail sign-in.", 502)
    return GENERIC_SENT if purpose != "LINK" else "A code has been sent on WhatsApp."


async def verify_otp(phone_raw: str, purpose: str, code: str) -> int:
    """Check and consume a code; returns the user id it was issued for."""
    phone = normalize_phone(phone_raw)
    now = datetime.now(UTC)
    invalid = PhoneAuthError("Invalid or expired code")
    active = await db_client.otp_get_active(phone, purpose, now)
    if active is None or active["attempts"] >= MAX_ATTEMPTS:
        raise invalid
    await db_client.otp_bump_attempts(active["id"])
    if not hmac.compare_digest(active["code_hash"], _hash_code(phone, purpose, (code or "").strip())):
        raise invalid
    if not await db_client.otp_consume(active["id"]):
        raise invalid  # lost a race with a parallel request: single use
    if active["user_id"] is None:
        raise invalid
    return active["user_id"]
