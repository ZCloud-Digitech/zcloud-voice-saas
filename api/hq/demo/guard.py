"""OTP verification, toll-fraud limits and the mandatory "Can I call now?" gate.

All state is in Redis. Raw phone numbers live only in the session's own keys (15-minute TTL,
purged at session end); the longer-lived rate-limit counters are keyed by an HMAC of the number.
"""

from __future__ import annotations

import hashlib
import hmac
import re
import secrets

from api import constants
from api.hq.demo.store import SESSION_TTL_SECONDS, DemoStore, _k

OTP_TTL_SECONDS = 5 * 60
OTP_MAX_ATTEMPTS = 3
OTP_RESEND_COOLDOWN_SECONDS = 60
OTP_MAX_SENDS_PER_HOUR = 5
MAX_DEMO_CALLS_PER_DAY = 2
DAY_SECONDS = 24 * 3600
_PHONE = re.compile(r"^\+[1-9]\d{9,14}$")


class DemoGuardError(Exception):
    def __init__(self, message: str, status_code: int = 400, code: str = "demo_error"):
        super().__init__(message)
        self.message, self.status_code, self.code = message, status_code, code


def normalize_phone(phone: str) -> str:
    phone = re.sub(r"[\s\-()]", "", phone or "")
    if not _PHONE.match(phone):
        raise DemoGuardError("Enter the number in international format, e.g. +919876543210", 422, "bad_phone")
    allowed = [c.strip() for c in constants.DEMO_ALLOWED_COUNTRY_CODES.split(",") if c.strip()]
    if allowed and not any(phone.startswith(c) for c in allowed):
        raise DemoGuardError("Demo calls are not enabled for this country", 403, "country_blocked")
    return phone


def phone_key(phone: str) -> str:
    return hmac.new(constants.OSS_JWT_SECRET.encode(), phone.encode(), hashlib.sha256).hexdigest()[:32]


def _code_hash(session_id: str, code: str) -> str:
    return hmac.new(constants.OSS_JWT_SECRET.encode(), f"{session_id}:{code}".encode(), hashlib.sha256).hexdigest()


async def _send_otp(phone: str, code: str) -> None:
    from api.auth_phone import whatsapp

    await whatsapp.send_otp(phone, code)


# Injectable for tests (delivery and the outbound carrier).
guard_deps = {"send_otp": _send_otp}


class DemoGuard:
    def __init__(self, store: DemoStore):
        self.store = store
        self.r = store.redis

    async def send_otp(self, session_id: str, phone: str) -> None:
        if await self.store.get_meta(session_id) is None:
            raise DemoGuardError("Demo session expired", 404, "expired")
        phone = normalize_phone(phone)
        pk = phone_key(phone)
        if not await self.r.set(f"demo_rl:{pk}:cooldown", "1", nx=True, ex=OTP_RESEND_COOLDOWN_SECONDS):
            raise DemoGuardError("Please wait a minute before requesting another code", 429, "cooldown")
        sends = await self.r.incr(f"demo_rl:{pk}:sends")
        if sends == 1:
            await self.r.expire(f"demo_rl:{pk}:sends", 3600)
        if sends > OTP_MAX_SENDS_PER_HOUR:
            raise DemoGuardError("Too many codes requested for this number. Try again later.", 429, "otp_rate_limited")
        if int(await self.r.get(f"demo_rl:{pk}:calls") or 0) >= MAX_DEMO_CALLS_PER_DAY:
            raise DemoGuardError("This number already received the maximum demo calls today", 429, "call_limit")
        code = f"{secrets.randbelow(10**6):06d}"
        await self.store.set_phone(session_id, phone)
        await self.r.set(_k(session_id, "otp"), _code_hash(session_id, code), ex=OTP_TTL_SECONDS)
        await self.r.delete(_k(session_id, "otp_attempts"), _k(session_id, "verified"))
        try:
            await guard_deps["send_otp"](phone, code)
        except Exception as exc:  # noqa: BLE001 - report, never pretend it was sent
            await self.r.delete(_k(session_id, "otp"))
            raise DemoGuardError("Could not deliver the code. Check the number and WhatsApp setup.", 502, "otp_delivery") from exc

    async def verify_otp(self, session_id: str, code: str) -> None:
        stored = await self.r.get(_k(session_id, "otp"))
        if stored is None:
            raise DemoGuardError("The code expired. Request a new one.", 410, "otp_expired")
        attempts = await self.r.incr(_k(session_id, "otp_attempts"))
        await self.r.expire(_k(session_id, "otp_attempts"), OTP_TTL_SECONDS)
        if attempts > OTP_MAX_ATTEMPTS:
            await self.r.delete(_k(session_id, "otp"))
            raise DemoGuardError("Too many wrong codes. Request a new one.", 429, "otp_locked")
        if not hmac.compare_digest(stored, _code_hash(session_id, (code or "").strip())):
            if attempts >= OTP_MAX_ATTEMPTS:
                await self.r.delete(_k(session_id, "otp"))
            raise DemoGuardError("That code is not correct", 401, "otp_wrong")
        await self.r.delete(_k(session_id, "otp"), _k(session_id, "otp_attempts"))
        await self.r.set(_k(session_id, "verified"), "1", ex=SESSION_TTL_SECONDS)

    async def is_verified(self, session_id: str) -> bool:
        return bool(await self.r.get(_k(session_id, "verified")))

    async def confirm_and_reserve_call(self, session_id: str, *, confirmed: bool) -> str:
        """The "Can I call now?" gate. Needs a verified number AND an explicit confirmation; the
        verification is single-use and each number gets at most 2 demo calls per 24 hours."""
        if confirmed is not True:
            raise DemoGuardError("Confirm with 'Start Call' before the call is placed", 409, "not_confirmed")
        if not await self.is_verified(session_id):
            raise DemoGuardError("Verify the phone number first", 403, "not_verified")
        phone = await self.store.get_phone(session_id)
        if not phone:
            raise DemoGuardError("Demo session expired", 404, "expired")
        if not await self.r.delete(_k(session_id, "verified")):  # single use, race-safe
            raise DemoGuardError("Verify the phone number first", 403, "not_verified")
        pk = phone_key(phone)
        calls = await self.r.incr(f"demo_rl:{pk}:calls")
        if calls == 1:
            await self.r.expire(f"demo_rl:{pk}:calls", DAY_SECONDS)
        if calls > MAX_DEMO_CALLS_PER_DAY:
            await self.r.decr(f"demo_rl:{pk}:calls")
            raise DemoGuardError("This number already received the maximum demo calls today", 429, "call_limit")
        return phone
