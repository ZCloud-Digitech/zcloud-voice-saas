"""Client-facing Phase 5 settings: developer portal, CRM/ERP vault, telephony setup, human escalation."""

from __future__ import annotations

import hashlib
import secrets
from urllib.parse import urlparse

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from api.auth_phone import whatsapp
from api.db import db_client
from api.db.models import UserModel
from api.services.auth.depends import get_user
from api.services.phase5 import escalation, vault, webhooks
from api.services.security.outbound_url import SsrfError, assert_public_destination
from api.services.phase5.crm_sync import PROVIDERS
from api.utils.api_key import generate_zcloud_key

router = APIRouter(prefix="/client", tags=["client-phase5"])

SCOPES = ("calls:write", "calls:read", "agents:read")
BYOT_PROVIDERS = ("plivo", "exotel", "vobiz", "tata_tele", "twilio")
CARRIERS = {
    "jio": "Jio", "airtel": "Airtel", "vi": "Vi (Vodafone Idea)", "bsnl": "BSNL",
}


def _org(user: UserModel) -> int:
    if not user.selected_organization_id:
        raise HTTPException(400, "No organization selected")
    return user.selected_organization_id


def _https(url: str) -> str:
    p = urlparse(url)
    if p.scheme not in ("https", "http") or not p.netloc:
        raise HTTPException(422, "A valid http(s) URL is required")
    return url


async def _public_destination(url: str) -> None:
    try:
        await assert_public_destination(url)
    except SsrfError as exc:
        raise HTTPException(422, f"URL not allowed: {exc}") from exc


# ---------------- developer portal ----------------
class KeyCreate(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    scopes: list[str] = Field(min_length=1)


@router.get("/developer/keys")
async def list_keys(user: UserModel = Depends(get_user)):
    return {"keys": await db_client.client_key_list(_org(user)), "available_scopes": list(SCOPES)}


@router.post("/developer/keys")
async def create_key(body: KeyCreate, user: UserModel = Depends(get_user)):
    bad = [s for s in body.scopes if s not in SCOPES]
    if bad:
        raise HTTPException(422, f"Unknown scopes: {', '.join(bad)}")
    raw, key_hash, prefix = generate_zcloud_key()
    row = await db_client.client_key_create(_org(user), body.name, sorted(set(body.scopes)), key_hash, prefix, user.id)
    return {**row, "api_key": raw}  # the only time the plain key is shown


@router.delete("/developer/keys/{key_id}")
async def revoke_key(key_id: int, user: UserModel = Depends(get_user)):
    if not await db_client.client_key_revoke(_org(user), key_id):
        raise HTTPException(404, "Key not found")
    return {"revoked": True}


class HookCreate(BaseModel):
    url: str
    events: list[str] = Field(min_length=1)


@router.get("/developer/webhooks")
async def list_hooks(user: UserModel = Depends(get_user)):
    return {"webhooks": await db_client.webhook_endpoint_list(_org(user)), "available_events": list(webhooks.EVENTS)}


@router.post("/developer/webhooks")
async def create_hook(body: HookCreate, user: UserModel = Depends(get_user)):
    bad = [e for e in body.events if e not in webhooks.EVENTS]
    if bad:
        raise HTTPException(422, f"Unknown events: {', '.join(bad)}")
    await _public_destination(body.url)
    row = await db_client.webhook_endpoint_create(_org(user), _https(body.url), sorted(set(body.events)),
                                                  "whsec_" + secrets.token_urlsafe(24))
    return row  # includes the signing secret once


@router.delete("/developer/webhooks/{endpoint_id}")
async def delete_hook(endpoint_id: int, user: UserModel = Depends(get_user)):
    if not await db_client.webhook_endpoint_delete(_org(user), endpoint_id):
        raise HTTPException(404, "Webhook not found")
    return {"deleted": True}


@router.get("/developer/mcp-snippet")
async def mcp_snippet(user: UserModel = Depends(get_user)):
    from api.constants import BACKEND_API_ENDPOINT  # noqa: PLC0415

    url = f"{BACKEND_API_ENDPOINT.rstrip('/')}/api/v1/mcp/"
    cfg = {"mcpServers": {"zcloud": {"url": url, "headers": {"Authorization": "Bearer zc_live_YOUR_KEY"}}}}
    return {"name": "Z Cloud MCP Server", "url": url, "config": cfg,
            "claude_cli": f'claude mcp add --transport http zcloud {url} --header "Authorization: Bearer zc_live_YOUR_KEY"'}


# ---------------- CRM / ERP vault ----------------
class CrmCreate(BaseModel):
    provider: str
    name: str = Field(min_length=1, max_length=80)
    endpoint_url: str | None = None
    api_key: str = Field(min_length=1)
    extra_headers: dict[str, str] = Field(default_factory=dict)
    field_mapping: dict[str, str] = Field(default_factory=dict)
    sync_on_outcomes: list[str] = Field(default_factory=list)


@router.get("/crm")
async def list_crm(user: UserModel = Depends(get_user)):
    return {"integrations": await db_client.crm_list(_org(user)), "providers": list(PROVIDERS),
            "vault_ready": vault.is_configured()}


@router.post("/crm")
async def create_crm(body: CrmCreate, user: UserModel = Depends(get_user)):
    if body.provider not in PROVIDERS:
        raise HTTPException(422, "Unsupported provider")
    if body.provider in ("odoo", "custom") and not body.endpoint_url:
        raise HTTPException(422, "endpoint_url is required for this provider")
    if body.endpoint_url:
        await _public_destination(_https(body.endpoint_url))
    if not vault.is_configured():
        raise HTTPException(503, "Credential vault is not configured on this server")
    enc = vault.encrypt({"api_key": body.api_key, "headers": body.extra_headers})
    return await db_client.crm_create(_org(user), provider=body.provider, name=body.name,
                                      endpoint_url=body.endpoint_url, encrypted_credentials=enc,
                                      field_mapping=body.field_mapping, sync_on_outcomes=body.sync_on_outcomes)


@router.delete("/crm/{crm_id}")
async def delete_crm(crm_id: int, user: UserModel = Depends(get_user)):
    if not await db_client.crm_delete(_org(user), crm_id):
        raise HTTPException(404, "Integration not found")
    return {"deleted": True}


# ---------------- telephony setup ----------------
def forwarding_guide(carrier: str, virtual_number: str) -> dict:
    n = virtual_number
    return {"carrier": CARRIERS[carrier], "steps": [
        {"title": "Forward all calls", "dial": f"*21*{n}#"},
        {"title": "Forward when busy", "dial": f"*67*{n}#"},
        {"title": "Forward when unanswered", "dial": f"*61*{n}#"},
        {"title": "Forward when unreachable", "dial": f"*62*{n}#"},
        {"title": "Cancel all forwarding", "dial": "##002#"},
    ], "note": "Dial from the SIM you want to forward, then press call. Some plans need the code without the leading *."}


class SimSetup(BaseModel):
    carrier: str
    sim_number: str = Field(min_length=10, max_length=16)
    virtual_number: str = Field(min_length=6, max_length=16)


class SimVerify(BaseModel):
    code: str = Field(min_length=6, max_length=6)


def _hash(code: str, number: str) -> str:
    return hashlib.sha256(f"{number}:{code}".encode()).hexdigest()


@router.get("/telephony-setup")
async def get_setup(user: UserModel = Depends(get_user)):
    org = _org(user)
    sim = await db_client.get_configuration_value(org, "INDIAN_SIM_FORWARDING") or {}
    byot = await db_client.get_configuration_value(org, "BYOT_TRUNK") or {}
    return {"carriers": CARRIERS, "byot_providers": list(BYOT_PROVIDERS),
            "sim": {k: v for k, v in sim.items() if k != "code_hash"},
            "byot": {k: v for k, v in byot.items() if k != "credentials"}}


@router.post("/telephony-setup/sim")
async def setup_sim(body: SimSetup, user: UserModel = Depends(get_user)):
    if body.carrier not in CARRIERS:
        raise HTTPException(422, "Unsupported carrier")
    code = f"{secrets.randbelow(10**6):06d}"
    delivered = False
    try:
        await whatsapp.send_alert(body.sim_number, f"Z Cloud caller-ID verification code: {code}")
        delivered = True
    except whatsapp.WhatsAppError:
        pass
    await db_client.upsert_configuration(_org(user), "INDIAN_SIM_FORWARDING", {
        "carrier": body.carrier, "sim_number": body.sim_number, "virtual_number": body.virtual_number,
        "verified": False, "code_hash": _hash(code, body.sim_number)})
    return {"guide": forwarding_guide(body.carrier, body.virtual_number), "verification_sent": delivered}


@router.post("/telephony-setup/sim/verify")
async def verify_sim(body: SimVerify, user: UserModel = Depends(get_user)):
    org = _org(user)
    sim = await db_client.get_configuration_value(org, "INDIAN_SIM_FORWARDING")
    if not sim or not secrets.compare_digest(sim.get("code_hash", ""), _hash(body.code, sim.get("sim_number", ""))):
        raise HTTPException(400, "Incorrect verification code")
    await db_client.upsert_configuration(org, "INDIAN_SIM_FORWARDING", {**sim, "verified": True, "code_hash": ""})
    return {"verified": True}


class ByotSetup(BaseModel):
    provider: str
    credentials: dict[str, str] = Field(min_length=1)
    caller_id: str | None = None


@router.post("/telephony-setup/byot")
async def setup_byot(body: ByotSetup, user: UserModel = Depends(get_user)):
    if body.provider not in BYOT_PROVIDERS:
        raise HTTPException(422, "Unsupported provider")
    if not vault.is_configured():
        raise HTTPException(503, "Credential vault is not configured on this server")
    await db_client.upsert_configuration(_org(user), "BYOT_TRUNK", {
        "provider": body.provider, "caller_id": body.caller_id,
        "credentials": vault.encrypt(body.credentials), "fields": sorted(body.credentials)})
    return {"saved": True, "provider": body.provider}


# ---------------- human escalation ----------------
class Triggers(BaseModel):
    caller_requests_human: bool = True
    angry_mood: bool = True
    keywords: list[str] = Field(default_factory=list)


class EscalationSettings(BaseModel):
    enabled: bool = False
    human_number: str = ""
    notify_whatsapp_number: str = ""
    fcm_token: str = ""
    triggers: Triggers = Triggers()


@router.get("/escalation")
async def get_escalation(user: UserModel = Depends(get_user)):
    return escalation.merge_settings(await db_client.get_configuration_value(_org(user), escalation.CONFIG_KEY))


@router.put("/escalation")
async def put_escalation(body: EscalationSettings, user: UserModel = Depends(get_user)):
    if body.enabled and not body.human_number.strip():
        raise HTTPException(422, "human_number is required when escalation is enabled")
    await db_client.upsert_configuration(_org(user), escalation.CONFIG_KEY, body.model_dump())
    return body


@router.get("/escalations")
async def list_escalations(user: UserModel = Depends(get_user)):
    return {"escalations": await db_client.escalation_list(_org(user))}


@router.post("/escalations/{escalation_id}/ack")
async def ack_escalation(escalation_id: int, user: UserModel = Depends(get_user)):
    if not await db_client.escalation_acknowledge(_org(user), escalation_id):
        raise HTTPException(404, "Escalation not found")
    return {"acknowledged": True}


class EscalateRequest(BaseModel):
    workflow_run_id: int | None = None
    transcript_text: str = ""
    mood: str = ""
    caller_name: str | None = None
    caller_number: str | None = None
    issue_summary: str = ""
    attempted_resolution: str = ""


@router.post("/escalations/evaluate")
async def evaluate(body: EscalateRequest, user: UserModel = Depends(get_user)):
    """Run trigger rules; on a hit, send the Root-Cause Brief and return the number to bridge to."""
    org = _org(user)
    settings = escalation.merge_settings(await db_client.get_configuration_value(org, escalation.CONFIG_KEY))
    trigger = escalation.detect_trigger(settings, transcript_text=body.transcript_text, mood=body.mood)
    if not trigger:
        return {"escalated": False}
    brief = escalation.build_brief(caller_name=body.caller_name, caller_number=body.caller_number, mood=body.mood,
                                   issue_summary=body.issue_summary, attempted_resolution=body.attempted_resolution,
                                   trigger=trigger)
    row = await escalation.escalate(org, workflow_run_id=body.workflow_run_id, trigger=trigger, brief=brief,
                                    settings=settings)
    return {"escalated": True, **row}
