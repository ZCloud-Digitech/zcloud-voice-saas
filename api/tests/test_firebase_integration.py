"""Tests for Firebase Auth session exchange, Cloud Storage helpers, and Sign-In Security Alert emails."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from api import constants
from api.routes import auth as auth_routes
from api.schemas.auth import FirebaseSessionRequest
from api.services.auth import security_email
from api.services.phase5 import firebase_adapter


def test_build_signin_alert_email_contains_details():
    subject, text_body, html_body = security_email.build_signin_alert_email(
        recipient_email="zclouddigitech@gmail.com",
        method="google.com",
        portal="hq",
        ip_address="203.0.113.10",
        user_agent="Mozilla/5.0",
    )
    assert "Google OAuth" in subject
    assert "zclouddigitech@gmail.com" in text_body
    assert "HQ Super Admin Portal" in html_body
    assert "203.0.113.10" in html_body
    assert "Google OAuth" in html_body


@pytest.mark.asyncio
async def test_firebase_storage_disabled_returns_none(monkeypatch):
    monkeypatch.setattr(constants, "FIREBASE_SERVICE_ACCOUNT_JSON", "")
    monkeypatch.setattr(constants, "FIREBASE_STORAGE_BUCKET", "")
    assert not firebase_adapter.storage_enabled()
    assert await firebase_adapter.upload_bytes("recordings/1.wav", b"abc") is None
    assert await firebase_adapter.generate_signed_url("recordings/1.wav") is None
    assert await firebase_adapter.delete_blob("recordings/1.wav") is False


@pytest.mark.asyncio
async def test_firebase_session_unconfigured_returns_503(monkeypatch):
    from fastapi import HTTPException

    monkeypatch.setattr(constants, "FIREBASE_SERVICE_ACCOUNT_JSON", "")
    req = SimpleNamespace(client=SimpleNamespace(host="127.0.0.1"), headers={})
    with pytest.raises(HTTPException) as exc:
        await auth_routes.firebase_session(
            FirebaseSessionRequest(id_token="fake-token", portal="customer"),
            req,
        )
    assert exc.value.status_code == 503


@pytest.mark.asyncio
async def test_firebase_session_hq_super_admin_and_alert(monkeypatch):
    monkeypatch.setattr(
        firebase_adapter,
        "verify_id_token",
        AsyncMock(
            return_value={
                "uid": "fb-uid-1",
                "email": "zclouddigitech@gmail.com",
                "email_verified": True,
                "firebase": {"sign_in_provider": "google.com"},
            }
        ),
    )
    fake_user = SimpleNamespace(
        id=42,
        email="zclouddigitech@gmail.com",
        provider_id="firebase:fb-uid-1",
        selected_organization_id=None,
    )
    monkeypatch.setattr(auth_routes.db_client, "get_user_by_email", AsyncMock(return_value=fake_user))
    monkeypatch.setattr(auth_routes.db_client, "hq_ensure_super_admin", AsyncMock())
    monkeypatch.setattr(auth_routes.gsheets, "record_auth_for_user", AsyncMock())

    from api.hq import service as hq_service

    monkeypatch.setattr(hq_service, "get_admin_for_user", AsyncMock(return_value={"role": "SUPER_ADMIN", "status": "ACTIVE"}))
    monkeypatch.setattr(hq_service, "audit", AsyncMock())

    alert_mock = MagicMock()
    monkeypatch.setattr(auth_routes, "schedule_signin_alert", alert_mock)

    req = SimpleNamespace(
        client=SimpleNamespace(host="10.0.0.1"),
        headers={"user-agent": "pytest"},
        scope={"client": ("10.0.0.1", 1)},
    )
    resp = await auth_routes.firebase_session(
        FirebaseSessionRequest(id_token="valid-token", portal="hq"),
        req,
    )
    assert resp.is_super_admin is True
    assert resp.role == "SUPER_ADMIN"
    assert resp.email == "zclouddigitech@gmail.com"
    assert resp.token
    alert_mock.assert_called_once()
