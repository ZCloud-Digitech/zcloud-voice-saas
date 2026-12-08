"""Thin Razorpay REST client (Orders API) and signature helpers. No SDK, no DB access."""

from __future__ import annotations

import hashlib
import hmac
import secrets

import httpx

from api import constants


class RazorpayError(Exception):
    def __init__(self, message: str, status_code: int = 502):
        super().__init__(message)
        self.message = message
        self.status_code = status_code


def is_configured() -> bool:
    return bool(constants.RAZORPAY_KEY_ID and constants.RAZORPAY_KEY_SECRET)


def webhook_configured() -> bool:
    return bool(constants.RAZORPAY_WEBHOOK_SECRET)


def _hmac_hex(secret: str, message: bytes) -> str:
    return hmac.new(secret.encode(), message, hashlib.sha256).hexdigest()


def verify_checkout_signature(order_id: str, payment_id: str, signature: str) -> bool:
    """Checkout handler signature: HMAC-SHA256(key_secret, "<order_id>|<payment_id>")."""
    if not (constants.RAZORPAY_KEY_SECRET and order_id and payment_id and signature):
        return False
    expected = _hmac_hex(constants.RAZORPAY_KEY_SECRET, f"{order_id}|{payment_id}".encode())
    return hmac.compare_digest(expected, signature.strip())


def verify_webhook_signature(raw_body: bytes, signature: str | None) -> bool:
    """Webhook signature: HMAC-SHA256(webhook_secret, raw request body), hex."""
    if not (constants.RAZORPAY_WEBHOOK_SECRET and signature):
        return False
    expected = _hmac_hex(constants.RAZORPAY_WEBHOOK_SECRET, raw_body)
    return hmac.compare_digest(expected, signature.strip())


async def create_order(*, amount_minor: int, currency: str, notes: dict[str, str]) -> dict:
    if not is_configured():
        raise RazorpayError("Online payment is not configured on this server", 503)
    payload = {
        "amount": amount_minor,
        "currency": currency,
        "receipt": f"zcv_{secrets.token_hex(8)}",
        "notes": notes,
    }
    try:
        async with httpx.AsyncClient(timeout=15) as client:
            resp = await client.post(
                f"{constants.RAZORPAY_API_BASE}/orders",
                json=payload,
                auth=(constants.RAZORPAY_KEY_ID, constants.RAZORPAY_KEY_SECRET),
            )
    except httpx.HTTPError as exc:
        raise RazorpayError(f"Could not reach Razorpay: {type(exc).__name__}") from exc
    if resp.status_code >= 400:
        raise RazorpayError(f"Razorpay rejected the order (HTTP {resp.status_code})")
    data = resp.json()
    if not data.get("id"):
        raise RazorpayError("Razorpay returned an unexpected response")
    return data
