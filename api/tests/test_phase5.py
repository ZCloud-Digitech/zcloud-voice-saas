"""Phase 5: scoped public API, outbound trigger, encrypted CRM vault, escalation brief, Firebase fallback."""

import base64
import hashlib
import os
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi import HTTPException

from api import constants
from api.auth_phone import service as phone_service
from api.routes import client_developer, public_calls
from api.services.phase5 import crm_sync, escalation, firebase_adapter, vault

RAW_KEY = "zc_live_" + "a" * 32
KEY = base64.b64encode(os.urandom(32)).decode()


@pytest.fixture
def vault_key(monkeypatch):
    monkeypatch.setattr(constants, "VAULT_ENCRYPTION_KEY", KEY)


# ---------------- vault ----------------
def test_vault_roundtrip_and_tamper(vault_key):
    token = vault.encrypt({"api_key": "secret-123"})
    assert "secret-123" not in token
    assert vault.decrypt(token) == {"api_key": "secret-123"}
    blob = bytearray(base64.b64decode(token[3:]))
    blob[-1] ^= 1
    with pytest.raises(vault.VaultError):
        vault.decrypt("v1:" + base64.b64encode(bytes(blob)).decode())


def test_vault_requires_valid_key(monkeypatch):
    monkeypatch.setattr(constants, "VAULT_ENCRYPTION_KEY", "")
    assert not vault.is_configured()
    monkeypatch.setattr(constants, "VAULT_ENCRYPTION_KEY", "short")
    with pytest.raises(vault.VaultError):
        vault.encrypt({})


@pytest.mark.asyncio
async def test_crm_storage_is_encrypted(vault_key, monkeypatch):
    stored = {}

    async def fake_create(org, **kw):
        stored.update(kw)
        return {"id": 1}

    monkeypatch.setattr(client_developer.db_client, "crm_create", fake_create)
    user = MagicMock(selected_organization_id=7)
    body = client_developer.CrmCreate(provider="hubspot", name="HS", api_key="pat-super-secret",
                                      field_mapping={"email": "lead.email"})
    await client_developer.create_crm(body, user)
    assert "pat-super-secret" not in stored["encrypted_credentials"]
    assert vault.decrypt(stored["encrypted_credentials"])["api_key"] == "pat-super-secret"


@pytest.mark.asyncio
async def test_crm_refused_without_vault_key(monkeypatch):
    monkeypatch.setattr(constants, "VAULT_ENCRYPTION_KEY", "")
    with pytest.raises(HTTPException) as e:
        await client_developer.create_crm(
            client_developer.CrmCreate(provider="zoho", name="Z", api_key="k"), MagicMock(selected_organization_id=1))
    assert e.value.status_code == 503


def test_crm_mapping_and_request_shape():
    call = {"lead": {"name": "Asha", "email": "a@x.in", "phone": ""}}
    fields = crm_sync.map_fields({"email": "lead.email", "firstname": "lead.name", "phone": "lead.phone"}, call)
    assert fields == {"email": "a@x.in", "firstname": "Asha"}
    url, headers, body = crm_sync.build_request("hubspot", None, {"api_key": "t"}, fields)
    assert url.endswith("/contacts") and headers["Authorization"] == "Bearer t" and body == {"properties": fields}


# ---------------- public API key auth ----------------
@pytest.mark.asyncio
async def test_public_key_auth(monkeypatch):
    validate = AsyncMock(return_value={"organization_id": 3, "created_by": 9, "scopes": ["calls:read"]})
    monkeypatch.setattr(public_calls.db_client, "client_key_validate", validate)
    dep = public_calls.require_scope("calls:read")
    principal = await dep(authorization=f"Bearer {RAW_KEY}")
    assert principal.organization_id == 3
    validate.assert_awaited_once_with(hashlib.sha256(RAW_KEY.encode()).hexdigest())

    with pytest.raises(HTTPException) as e:
        await public_calls.require_scope("calls:write")(authorization=f"Bearer {RAW_KEY}")
    assert e.value.status_code == 403
    with pytest.raises(HTTPException) as e:
        await dep(authorization="Bearer dgr_nope")
    assert e.value.status_code == 401
    monkeypatch.setattr(public_calls.db_client, "client_key_validate", AsyncMock(return_value=None))
    with pytest.raises(HTTPException) as e:
        await dep(authorization=f"Bearer {RAW_KEY}")
    assert e.value.status_code == 401


@pytest.mark.asyncio
async def test_create_key_rejects_unknown_scope():
    with pytest.raises(HTTPException) as e:
        await client_developer.create_key(client_developer.KeyCreate(name="k", scopes=["admin:all"]),
                                          MagicMock(selected_organization_id=1, id=1))
    assert e.value.status_code == 422


@pytest.mark.asyncio
async def test_create_key_returns_plain_key_once(monkeypatch):
    seen = {}

    async def fake(org, name, scopes, key_hash, prefix, created_by):
        seen.update(hash=key_hash)
        return {"id": 1, "key_prefix": prefix}

    monkeypatch.setattr(client_developer.db_client, "client_key_create", fake)
    out = await client_developer.create_key(client_developer.KeyCreate(name="k", scopes=["calls:read"]),
                                            MagicMock(selected_organization_id=1, id=1))
    assert out["api_key"].startswith("zc_live_")
    assert seen["hash"] == hashlib.sha256(out["api_key"].encode()).hexdigest()


# ---------------- outbound call trigger ----------------
@pytest.mark.asyncio
async def test_outbound_triggers_call_in_key_org(monkeypatch):
    import api.routes.telephony as tel

    user = MagicMock(selected_organization_id=None)
    monkeypatch.setattr(public_calls.db_client, "get_user_by_id", AsyncMock(return_value=user))
    init = AsyncMock(return_value={"message": "ok", "workflow_run_id": 55})
    monkeypatch.setattr(tel, "initiate_call", init)
    principal = public_calls.PublicPrincipal(organization_id=4, created_by=2, scopes=["calls:write"])
    out = await public_calls.outbound(public_calls.OutboundCall(workflow_id=1, phone_number="+919999999999"), principal)
    assert out == {"id": 55, "status": "initiated"}
    assert init.await_args.args[1].selected_organization_id == 4
    assert init.await_args.args[0].phone_number == "+919999999999"


@pytest.mark.asyncio
async def test_get_call_scoped_to_org(monkeypatch):
    get = AsyncMock(return_value=None)
    monkeypatch.setattr(public_calls.db_client, "get_workflow_run", get)
    principal = public_calls.PublicPrincipal(organization_id=4, created_by=2, scopes=["calls:read"])
    with pytest.raises(HTTPException) as e:
        await public_calls.get_call(12, principal)
    assert e.value.status_code == 404
    get.assert_awaited_once_with(12, organization_id=4)


# ---------------- human escalation ----------------
def _settings(**kw):
    return escalation.merge_settings({"enabled": True, "human_number": "+911234567890", **kw})


def test_escalation_triggers():
    s = _settings(triggers={"keywords": ["refund"]})
    assert escalation.detect_trigger(s, transcript_text="I want a REFUND now") == "keyword"
    assert escalation.detect_trigger(s, transcript_text="can I talk to a real person") == "caller_requested_human"
    assert escalation.detect_trigger(s, transcript_text="hello", mood="Angry") == "angry_mood"
    assert escalation.detect_trigger(s, transcript_text="hello", mood="happy") is None
    assert escalation.detect_trigger(escalation.merge_settings({}), transcript_text="real person") is None


@pytest.mark.asyncio
async def test_escalation_sends_root_cause_brief(monkeypatch):
    dispatched, wa, push = AsyncMock(return_value=1), AsyncMock(), AsyncMock(return_value=True)
    created = AsyncMock(side_effect=lambda org, **kw: {"id": 1, **kw})
    monkeypatch.setattr(escalation.webhooks, "dispatch_event", dispatched)
    monkeypatch.setattr(escalation.whatsapp, "send_alert", wa)
    monkeypatch.setattr(escalation.firebase_adapter, "send_push", push)
    monkeypatch.setattr(escalation.db_client, "escalation_create", created)
    brief = escalation.build_brief(caller_name="Ravi", caller_number="+91999", mood="angry",
                                   issue_summary="Double charged", attempted_resolution="Offered refund ticket",
                                   trigger="angry_mood")
    s = _settings(notify_whatsapp_number="+918888888888", fcm_token="tok")
    out = await escalation.escalate(5, workflow_run_id=77, trigger="angry_mood", brief=brief, settings=s)
    assert dispatched.await_args.args[1] == "human.escalated"
    assert "Double charged" in wa.await_args.args[1] and "Offered refund ticket" in wa.await_args.args[1]
    assert out["delivery"] == {"dashboard": True, "webhook": True, "whatsapp": True, "push": True}
    assert out["transfer_to"] == "+911234567890"


# ---------------- Firebase ----------------
@pytest.mark.asyncio
async def test_firebase_disabled_without_env(monkeypatch):
    monkeypatch.setattr(constants, "FIREBASE_SERVICE_ACCOUNT_JSON", "")
    assert not firebase_adapter.is_enabled()
    assert await firebase_adapter.send_push("tok", "t", "b") is False
    assert await firebase_adapter.send_sms_otp("+91999", "123456") is False


@pytest.mark.asyncio
async def test_otp_falls_back_to_firebase_sms(monkeypatch):
    sms = AsyncMock(return_value=True)
    monkeypatch.setattr(phone_service.whatsapp, "is_configured", lambda: False)
    monkeypatch.setattr(phone_service.firebase_adapter, "send_sms_otp", sms)
    assert await phone_service._deliver_code("+91999", "123456") is True
    sms.assert_awaited_once_with("+91999", "123456")

    monkeypatch.setattr(phone_service.whatsapp, "is_configured", lambda: True)
    monkeypatch.setattr(phone_service.whatsapp, "send_otp", AsyncMock(side_effect=phone_service.whatsapp.WhatsAppError("x")))
    assert await phone_service._deliver_code("+91999", "123456") is True
    monkeypatch.setattr(phone_service.firebase_adapter, "send_sms_otp", AsyncMock(return_value=False))
    assert await phone_service._deliver_code("+91999", "123456") is False
