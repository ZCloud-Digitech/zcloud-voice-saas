"""Optional Firebase hooks, disabled unless ``FIREBASE_SERVICE_ACCOUNT_JSON`` is set.

* FCM push (HTTP v1) for human escalations and hot leads.
* SMS OTP fallback: posts ``{phone, code}`` to the client's own Cloud Function (``FIREBASE_SMS_FUNCTION_URL``),
  authenticated with a Google ID token. Firebase has no "send arbitrary SMS" API, so the function does the send.
"""

from __future__ import annotations

import json
import os

import httpx
from loguru import logger

from api import constants


def _info() -> dict | None:
    raw = (constants.FIREBASE_SERVICE_ACCOUNT_JSON or "").strip()
    if not raw:
        return None
    try:
        if raw.startswith("{"):
            return json.loads(raw)
        if os.path.isfile(raw):
            with open(raw) as f:
                return json.load(f)
    except (ValueError, OSError):
        logger.warning("FIREBASE_SERVICE_ACCOUNT_JSON is set but unreadable; Firebase hooks disabled")
    return None


def is_enabled() -> bool:
    return _info() is not None


def sms_enabled() -> bool:
    return is_enabled() and bool(os.getenv("FIREBASE_SMS_FUNCTION_URL"))


def _access_token(info: dict) -> str:
    from google.auth.transport.requests import Request
    from google.oauth2 import service_account

    creds = service_account.Credentials.from_service_account_info(
        info, scopes=["https://www.googleapis.com/auth/firebase.messaging"])
    creds.refresh(Request())
    return creds.token


def _id_token(info: dict, audience: str) -> str:
    from google.auth.transport.requests import Request
    from google.oauth2 import service_account

    creds = service_account.IDTokenCredentials.from_service_account_info(info, target_audience=audience)
    creds.refresh(Request())
    return creds.token


async def send_push(token: str, title: str, body: str, data: dict[str, str] | None = None) -> bool:
    """Returns False (never raises) when disabled or on delivery failure."""
    info = _info()
    if not info or not token:
        return False
    try:
        access = _access_token(info)
        url = f"https://fcm.googleapis.com/v1/projects/{info['project_id']}/messages:send"
        msg = {"message": {"token": token, "notification": {"title": title, "body": body},
                           "data": {k: str(v) for k, v in (data or {}).items()}}}
        async with httpx.AsyncClient(timeout=10) as client:
            resp = await client.post(url, json=msg, headers={"Authorization": f"Bearer {access}"})
        return resp.status_code < 400
    except Exception as exc:
        logger.warning("FCM push failed: {}", type(exc).__name__)
        return False


async def send_sms_otp(phone_e164: str, code: str) -> bool:
    info = _info()
    url = os.getenv("FIREBASE_SMS_FUNCTION_URL", "")
    if not info or not url:
        return False
    try:
        idtok = _id_token(info, url)
        async with httpx.AsyncClient(timeout=10) as client:
            resp = await client.post(url, json={"phone": phone_e164, "code": code},
                                     headers={"Authorization": f"Bearer {idtok}"})
        return resp.status_code < 400
    except Exception as exc:
        logger.warning("Firebase SMS fallback failed: {}", type(exc).__name__)
        return False
