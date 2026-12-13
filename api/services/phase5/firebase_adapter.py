"""Firebase Admin integration: Auth ID-token verification, Cloud Storage, FCM push, and SMS OTP fallback.

Disabled gracefully unless ``FIREBASE_SERVICE_ACCOUNT_JSON`` is configured.
"""

from __future__ import annotations

import asyncio
import json
import os
from datetime import timedelta
from typing import Any

import httpx
from loguru import logger

from api import constants


class FirebaseAuthError(Exception):
    """Raised when Firebase Admin is unconfigured or an ID token fails verification."""

    def __init__(self, message: str, status_code: int = 401):
        super().__init__(message)
        self.message = message
        self.status_code = status_code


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


def storage_bucket_name() -> str:
    if constants.FIREBASE_STORAGE_BUCKET:
        return constants.FIREBASE_STORAGE_BUCKET.strip()
    info = _info()
    pid = (constants.FIREBASE_PROJECT_ID or (info or {}).get("project_id") or "").strip()
    return f"{pid}.firebasestorage.app" if pid else ""


def storage_enabled() -> bool:
    return is_enabled() and bool(storage_bucket_name())


def _get_app():
    """Lazily initialize and return the default ``firebase_admin.App``."""
    info = _info()
    if not info:
        return None
    import firebase_admin
    from firebase_admin import credentials

    if firebase_admin._apps:
        return firebase_admin.get_app()

    options: dict[str, Any] = {}
    bucket = storage_bucket_name()
    if bucket:
        options["storageBucket"] = bucket
    try:
        return firebase_admin.initialize_app(credentials.Certificate(info), options or None)
    except ValueError:
        return firebase_admin.get_app()


async def verify_id_token(id_token: str) -> dict[str, Any]:
    """Verify a Firebase ID token from the Web SDK and return decoded claims."""
    if not (id_token or "").strip():
        raise FirebaseAuthError("Missing Firebase ID token", 400)
    app = _get_app()
    if app is None:
        raise FirebaseAuthError("Firebase authentication is not configured on this server.", 503)

    from firebase_admin import auth as fb_auth

    try:
        decoded = await asyncio.to_thread(fb_auth.verify_id_token, id_token, app=app)
        return dict(decoded)
    except Exception as exc:
        logger.warning("Firebase ID token verification failed: {}", type(exc).__name__)
        raise FirebaseAuthError("Invalid or expired Firebase sign-in token.", 401) from exc


# ---------------------------------------------------------------------------
# Firebase Cloud Storage (call recordings & knowledge-base documents)
# ---------------------------------------------------------------------------


def _bucket():
    app = _get_app()
    name = storage_bucket_name()
    if app is None or not name:
        return None
    from firebase_admin import storage as fb_storage

    return fb_storage.bucket(name, app=app)


async def upload_bytes(
    blob_path: str,
    data: bytes,
    content_type: str = "application/octet-stream",
) -> str | None:
    """Upload raw bytes to Firebase Cloud Storage. Returns ``gs://bucket/path`` or None."""
    bucket = _bucket()
    if bucket is None:
        return None

    def _do() -> str:
        blob = bucket.blob(blob_path.lstrip("/"))
        blob.upload_from_string(data, content_type=content_type)
        return f"gs://{bucket.name}/{blob.name}"

    try:
        return await asyncio.to_thread(_do)
    except Exception as exc:
        logger.warning("Firebase Storage upload_bytes failed for {}: {}", blob_path, type(exc).__name__)
        return None


async def upload_file(
    local_path: str,
    blob_path: str,
    content_type: str | None = None,
) -> str | None:
    """Upload a local file (e.g. recording or KB doc) to Firebase Cloud Storage."""
    bucket = _bucket()
    if bucket is None:
        return None

    def _do() -> str:
        blob = bucket.blob(blob_path.lstrip("/"))
        blob.upload_from_filename(local_path, content_type=content_type)
        return f"gs://{bucket.name}/{blob.name}"

    try:
        return await asyncio.to_thread(_do)
    except Exception as exc:
        logger.warning("Firebase Storage upload_file failed for {}: {}", blob_path, type(exc).__name__)
        return None


async def generate_signed_url(
    blob_path: str,
    expiration_minutes: int = 60,
    method: str = "GET",
) -> str | None:
    """Generate a v4 signed URL for a Firebase Storage object, or None if disabled/unavailable."""
    bucket = _bucket()
    if bucket is None:
        return None

    def _do() -> str:
        blob = bucket.blob(blob_path.lstrip("/"))
        return blob.generate_signed_url(
            version="v4",
            expiration=timedelta(minutes=expiration_minutes),
            method=method,
        )

    try:
        return await asyncio.to_thread(_do)
    except Exception as exc:
        logger.warning("Firebase Storage signed URL failed for {}: {}", blob_path, type(exc).__name__)
        return None


async def delete_blob(blob_path: str) -> bool:
    """Delete an object from Firebase Cloud Storage."""
    bucket = _bucket()
    if bucket is None:
        return False

    def _do() -> bool:
        blob = bucket.blob(blob_path.lstrip("/"))
        if blob.exists():
            blob.delete()
        return True

    try:
        return await asyncio.to_thread(_do)
    except Exception as exc:
        logger.warning("Firebase Storage delete failed for {}: {}", blob_path, type(exc).__name__)
        return False


# ---------------------------------------------------------------------------
# FCM Push Notifications (human escalations & hot leads)
# ---------------------------------------------------------------------------


def _access_token(info: dict) -> str:
    from google.auth.transport.requests import Request
    from google.oauth2 import service_account

    creds = service_account.Credentials.from_service_account_info(
        info, scopes=["https://www.googleapis.com/auth/firebase.messaging"]
    )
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
        msg = {
            "message": {
                "token": token,
                "notification": {"title": title, "body": body},
                "data": {k: str(v) for k, v in (data or {}).items()},
            }
        }
        async with httpx.AsyncClient(timeout=10) as client:
            resp = await client.post(url, json=msg, headers={"Authorization": f"Bearer {access}"})
        return resp.status_code < 400
    except Exception as exc:
        logger.warning("FCM push failed: {}", type(exc).__name__)
        return False


async def send_push_multicast(
    tokens: list[str],
    title: str,
    body: str,
    data: dict[str, str] | None = None,
) -> dict[str, int]:
    """Send an FCM push to multiple device tokens (e.g. team escalation / hot-lead alerts)."""
    clean = [t.strip() for t in tokens if t and t.strip()]
    if not clean or not is_enabled():
        return {"sent": 0, "failed": len(clean)}
    results = await asyncio.gather(*(send_push(tok, title, body, data) for tok in clean))
    sent = sum(1 for ok in results if ok)
    return {"sent": sent, "failed": len(clean) - sent}


# ---------------------------------------------------------------------------
# SMS OTP fallback
# ---------------------------------------------------------------------------


async def send_sms_otp(phone_e164: str, code: str) -> bool:
    info = _info()
    url = os.getenv("FIREBASE_SMS_FUNCTION_URL", "")
    if not info or not url:
        return False
    try:
        idtok = _id_token(info, url)
        async with httpx.AsyncClient(timeout=10) as client:
            resp = await client.post(
                url,
                json={"phone": phone_e164, "code": code},
                headers={"Authorization": f"Bearer {idtok}"},
            )
        return resp.status_code < 400
    except Exception as exc:
        logger.warning("Firebase SMS fallback failed: {}", type(exc).__name__)
        return False
