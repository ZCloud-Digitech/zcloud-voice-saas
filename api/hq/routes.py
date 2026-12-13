"""HTTP API for the Z Cloud Voice HQ portal (/api/v1/hq/...)."""

from __future__ import annotations

import time
from collections import defaultdict
from datetime import datetime
from typing import Any
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, EmailStr, Field

from api import constants
from api.db import db_client
from api.hq import google, service
from api.hq.deps import HqPrincipal, get_hq_principal, require
from api.hq.events import (
    EVENT_TYPES,
    new_secret,
    publish_event,
    validate_webhook_url,
)
from api.hq.permissions import PARTNER_ROLES, permissions_for
from api.hq.service import HqError
from api.services.security.rate_limit import client_ip as real_client_ip
from api.utils.auth import create_jwt_token

router = APIRouter(prefix="/hq", tags=["hq"])


def _raise(err: HqError):
    raise HTTPException(status_code=err.status_code, detail=err.message)


def _session_payload(user, admin) -> dict[str, Any]:
    return {
        "token": create_jwt_token(user.id, user.email),
        "email": user.email,
        "role": admin["role"],
        "permissions": permissions_for(admin["role"]),
    }


# --------------------------------------------------------------------------------------
# Auth: password + Google
# --------------------------------------------------------------------------------------


class HqLoginRequest(BaseModel):
    email: EmailStr
    password: str


@router.post("/auth/login")
async def hq_login(body: HqLoginRequest):
    try:
        user, admin = await service.authenticate_admin_password(
            body.email, body.password
        )
    except HqError as e:
        _raise(e)
    await service.audit(user, "hq.login.password")
    return _session_payload(user, admin)


@router.get("/auth/me")
async def hq_me(principal: HqPrincipal = Depends(get_hq_principal)):
    return {
        "email": principal.user.email,
        "role": principal.role,
        "permissions": permissions_for(principal.role),
    }


def _ui(path: str) -> str:
    return constants.UI_APP_URL.rstrip("/") + path


@router.get("/auth/google/start")
async def hq_google_start(invite: str | None = None):
    if not google.configured():
        return RedirectResponse(
            _ui("/hq-admin/login#error=google_not_configured"), status_code=302
        )
    state, challenge = google.new_state(invite)
    return RedirectResponse(google.authorization_url(state, challenge), status_code=302)


@router.get("/auth/google/callback")
async def hq_google_callback(
    code: str | None = None, state: str | None = None, error: str | None = None
):
    def fail(reason: str):
        return RedirectResponse(
            _ui(f"/hq-admin/login#error={quote(reason)}"), status_code=302
        )

    saved = google.read_state(state)
    if error:
        return fail("google_cancelled")
    if not saved or not code:
        return fail("google_state_invalid")
    try:
        profile = await google.fetch_profile(code, saved["v"])
    except Exception:
        return fail("google_failed")
    if not profile["email_verified"]:
        return fail("google_email_unverified")

    user = await db_client.get_user_by_email(profile["email"])
    admin = await service.get_admin_for_user(user.id) if user else None
    if admin is None and saved.get("inv"):
        # First sign-in of an invited partner: the verified Google address must match the invite.
        try:
            user = await service.accept_invite_for_verified_email(
                saved["inv"], profile["email"]
            )
        except HqError:
            return fail("invite_invalid")
        admin = await service.get_admin_for_user(user.id)
    if user is None or admin is None:
        # Same message as any other refusal: do not reveal who is an admin.
        return fail("not_authorized")
    await service.audit(user, "hq.login.google")
    from api.services import gsheets
    from api.services.auth.security_email import schedule_signin_alert

    await gsheets.record_auth_for_user("login", "google", user)
    schedule_signin_alert(recipient_email=user.email, method="google.com", portal="hq")
    payload = _session_payload(user, admin)
    return RedirectResponse(
        _ui(f"/hq-admin/login#token={quote(payload['token'])}"), status_code=302
    )


# --------------------------------------------------------------------------------------
# Invites (public activation + super-admin management)
# --------------------------------------------------------------------------------------


@router.get("/invites/{token}")
async def get_invite(token: str):
    try:
        return await service.describe_invite(token)
    except HqError as e:
        _raise(e)


class AcceptInviteRequest(BaseModel):
    password: str = Field(min_length=10, max_length=200)
    name: str | None = Field(default=None, max_length=200)


_accept_attempts: dict[str, list[float]] = defaultdict(list)


@router.post("/invites/{token}/accept")
async def accept_invite(token: str, body: AcceptInviteRequest, request: Request):
    # Small in-memory brute-force brake per IP + token prefix (tokens are 256-bit anyway).
    key = f"{real_client_ip(request.scope)}:{token[:8]}"
    now = time.time()
    _accept_attempts[key] = [t for t in _accept_attempts[key] if now - t < 600]
    if len(_accept_attempts[key]) >= 10:
        raise HTTPException(
            status_code=429, detail="Too many attempts. Try again later."
        )
    _accept_attempts[key].append(now)
    try:
        info = await service.describe_invite(token)
        user = await service.accept_invite(
            token, password=body.password, name=body.name
        )
    except HqError as e:
        _raise(e)
    if info["kind"] == "PARTNER_ADMIN":
        admin = await service.get_admin_for_user(user.id)
        return {"kind": "PARTNER_ADMIN", **_session_payload(user, admin)}
    return {
        "kind": "CLIENT_OWNER",
        "token": create_jwt_token(user.id, user.email),
        "email": user.email,
    }


class PartnerInviteRequest(BaseModel):
    email: EmailStr
    role: str


@router.post("/partners/invites")
async def invite_partner(
    body: PartnerInviteRequest,
    principal: HqPrincipal = Depends(require("partners:manage")),
):
    try:
        invite, link = await service.create_invite(
            principal.user, kind="PARTNER_ADMIN", email=body.email, role=body.role
        )
    except HqError as e:
        _raise(e)
    # The link is shown only when it could not be e-mailed.
    return {
        **invite,
        "activation_url": None if invite["email_sent"] else link,
        "allowed_roles": list(PARTNER_ROLES),
    }


@router.get("/partners/invites")
async def list_partner_invites(_: HqPrincipal = Depends(require("partners:manage"))):
    return await service.list_invites()


@router.delete("/partners/invites/{invite_id}")
async def revoke_partner_invite(
    invite_id: int, principal: HqPrincipal = Depends(require("partners:manage"))
):
    try:
        await service.revoke_invite(principal.user, invite_id)
    except HqError as e:
        _raise(e)
    return {"ok": True}


@router.get("/partners")
async def list_partners(_: HqPrincipal = Depends(require("partners:manage"))):
    return await service.list_admins()


class PartnerUpdateRequest(BaseModel):
    role: str | None = None
    status: str | None = None


@router.patch("/partners/{admin_id}")
async def update_partner(
    admin_id: int,
    body: PartnerUpdateRequest,
    principal: HqPrincipal = Depends(require("partners:manage")),
):
    try:
        return await service.update_admin(
            principal.user, admin_id, role=body.role, status=body.status
        )
    except HqError as e:
        _raise(e)


# --------------------------------------------------------------------------------------
# Clients (tenants), usage, calls
# --------------------------------------------------------------------------------------


@router.get("/summary")
async def summary(_: HqPrincipal = Depends(require("clients:read"))):
    return await service.platform_summary()


@router.get("/organizations")
async def organizations(
    q: str | None = None,
    status: str | None = None,
    limit: int = Query(50, le=200),
    offset: int = 0,
    _: HqPrincipal = Depends(require("clients:read")),
):
    return await service.list_organizations(
        q=q, status=status, limit=limit, offset=offset
    )


@router.get("/organizations/{org_id}")
async def organization_detail(
    org_id: int, _: HqPrincipal = Depends(require("clients:read"))
):
    try:
        return await service.get_organization(org_id)
    except HqError as e:
        _raise(e)


class OnboardRequest(BaseModel):
    business_name: str = Field(min_length=2, max_length=120)
    owner_email: EmailStr
    plan_name: str | None = Field(default=None, max_length=64)
    monthly_minutes_quota: int | None = Field(default=None, ge=0)
    plan_expires_at: datetime | None = None


@router.post("/organizations")
async def onboard(
    body: OnboardRequest, principal: HqPrincipal = Depends(require("clients:write"))
):
    try:
        return await service.onboard_organization(
            principal.user,
            business_name=body.business_name,
            owner_email=body.owner_email,
            plan_name=body.plan_name,
            monthly_minutes_quota=body.monthly_minutes_quota,
            plan_expires_at=body.plan_expires_at,
        )
    except HqError as e:
        _raise(e)


@router.get("/organizations/{org_id}/zcloud-key")
async def get_zcloud_key(
    org_id: int, _: HqPrincipal = Depends(require("clients:read"))
):
    from api.billing import zcloud_key

    return await zcloud_key.key_status(org_id)


@router.post("/organizations/{org_id}/zcloud-key/regenerate")
async def regenerate_zcloud_key(
    org_id: int, principal: HqPrincipal = Depends(require("clients:write"))
):
    """Rotates the key and e-mails the new plain key to the owner; it is never returned here."""
    from api.billing import zcloud_key
    from api.billing.emails import send_welcome_email

    org = await db_client.billing_get_org(org_id)
    if not org:
        raise HTTPException(404, "Organization not found")
    new_key = await zcloud_key.issue_for_org(org_id, rotate=True)
    sent = await send_welcome_email(
        org_id,
        plan_name=org["plan_name"],
        plan_expires_at=org["plan_expires_at"],
        api_key=new_key,
    )
    return {**await zcloud_key.key_status(org_id), "email_sent": sent.sent}


class SuspendRequest(BaseModel):
    reason: str = Field(min_length=3, max_length=500)


@router.post("/organizations/{org_id}/suspend")
async def suspend(
    org_id: int,
    body: SuspendRequest,
    principal: HqPrincipal = Depends(require("clients:write")),
):
    try:
        return await service.suspend_organization(principal.user, org_id, body.reason)
    except HqError as e:
        _raise(e)


@router.post("/organizations/{org_id}/activate")
async def activate(
    org_id: int, principal: HqPrincipal = Depends(require("clients:write"))
):
    try:
        return await service.activate_organization(principal.user, org_id)
    except HqError as e:
        _raise(e)


class PlanRequest(BaseModel):
    plan_name: str = Field(min_length=1, max_length=64)
    monthly_minutes_quota: int | None = Field(default=None, ge=0)
    plan_expires_at: datetime | None = None


@router.put("/organizations/{org_id}/plan")
async def set_plan(
    org_id: int,
    body: PlanRequest,
    principal: HqPrincipal = Depends(require("billing:write")),
):
    try:
        return await service.assign_plan(
            principal.user,
            org_id,
            plan_name=body.plan_name,
            monthly_minutes_quota=body.monthly_minutes_quota,
            plan_expires_at=body.plan_expires_at,
        )
    except HqError as e:
        _raise(e)


class PlanBody(BaseModel):
    name: str = Field(min_length=2, max_length=64)
    description: str | None = Field(default=None, max_length=500)
    amount_minor: int = Field(ge=0, description="Price in paise/cents")
    currency: str = "INR"
    validity_days: int = 30
    monthly_minutes_quota: int | None = None
    sort_order: int = 0


class PlanUpdateBody(PlanBody):
    is_active: bool | None = None


@router.get("/plans")
async def list_plans(_: HqPrincipal = Depends(require("clients:read"))):
    return await service.list_plans()


@router.post("/plans")
async def create_plan(
    body: PlanBody, principal: HqPrincipal = Depends(require("billing:write"))
):
    try:
        return await service.create_plan(principal.user, **body.model_dump())
    except HqError as e:
        _raise(e)


@router.put("/plans/{plan_id}")
async def update_plan(
    plan_id: int,
    body: PlanUpdateBody,
    principal: HqPrincipal = Depends(require("billing:write")),
):
    data = body.model_dump()
    is_active = data.pop("is_active")
    try:
        return await service.update_plan(
            principal.user, plan_id, is_active=is_active, **data
        )
    except HqError as e:
        _raise(e)


class AssignBillingPlanBody(BaseModel):
    plan_id: int | None = None


@router.put("/organizations/{org_id}/billing-plan")
async def assign_billing_plan(
    org_id: int,
    body: AssignBillingPlanBody,
    principal: HqPrincipal = Depends(require("billing:write")),
):
    try:
        return await service.assign_billing_plan(principal.user, org_id, body.plan_id)
    except HqError as e:
        _raise(e)


@router.get("/orders")
async def list_orders(
    organization_id: int | None = None,
    limit: int = Query(50, le=200),
    offset: int = 0,
    _: HqPrincipal = Depends(require("clients:read")),
):
    return await db_client.billing_list_orders(
        organization_id=organization_id, limit=limit, offset=offset
    )


@router.get("/calls")
async def calls(
    organization_id: int | None = None,
    limit: int = Query(50, le=200),
    offset: int = 0,
    _: HqPrincipal = Depends(require("calls:read")),
):
    return await service.list_calls(org_id=organization_id, limit=limit, offset=offset)


# --------------------------------------------------------------------------------------
# Demo requests (public submit + HQ management)
# --------------------------------------------------------------------------------------

public_router = APIRouter(prefix="/public", tags=["public"])
_demo_hits: dict[str, list[float]] = defaultdict(list)


class DemoRequestBody(BaseModel):
    name: str = Field(min_length=2, max_length=200)
    email: EmailStr
    company: str | None = Field(default=None, max_length=200)
    phone: str | None = Field(default=None, max_length=50)
    message: str | None = Field(default=None, max_length=2000)
    country: str | None = Field(default=None, max_length=2)
    website: str | None = None  # honeypot: real users never fill it


@public_router.post("/demo-requests")
async def submit_demo_request(body: DemoRequestBody, request: Request):
    if body.website:  # bot: pretend success
        return {"ok": True}
    ip = real_client_ip(request.scope)
    now = time.time()
    _demo_hits[ip] = [t for t in _demo_hits[ip] if now - t < 3600]
    if len(_demo_hits[ip]) >= 5:
        raise HTTPException(
            status_code=429, detail="Too many requests. Please try again later."
        )
    _demo_hits[ip].append(now)
    try:
        await service.create_demo_request(
            name=body.name,
            email=body.email,
            company=body.company,
            phone=body.phone,
            message=body.message,
            country=body.country,
        )
    except HqError as e:
        _raise(e)
    return {"ok": True}


@router.get("/demo-requests")
async def demo_requests(
    status: str | None = None,
    limit: int = Query(50, le=200),
    offset: int = 0,
    _: HqPrincipal = Depends(require("demo:read")),
):
    return await service.list_demo_requests(status, limit, offset)


class DemoStatusBody(BaseModel):
    status: str


@router.patch("/demo-requests/{request_id}")
async def update_demo(
    request_id: int,
    body: DemoStatusBody,
    principal: HqPrincipal = Depends(require("demo:write")),
):
    try:
        return await service.update_demo_request(
            principal.user, request_id, body.status
        )
    except HqError as e:
        _raise(e)


@router.get("/audit")
async def audit_log(
    limit: int = Query(100, le=200),
    offset: int = 0,
    _: HqPrincipal = Depends(require("audit:read")),
):
    return await service.list_audit(limit, offset)


# --------------------------------------------------------------------------------------
# Webhook endpoint registry (n8n etc.)
# --------------------------------------------------------------------------------------


class WebhookBody(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    url: str = Field(min_length=8, max_length=2000)
    events: list[str] = Field(default_factory=lambda: ["*"])
    enabled: bool = True


def _check_events(events: list[str]) -> list[str]:
    bad = [e for e in events if e != "*" and e not in EVENT_TYPES]
    if bad:
        raise HTTPException(
            status_code=422, detail=f"Unknown event type(s): {', '.join(bad)}"
        )
    return events or ["*"]


def _endpoint_dict(e: dict[str, Any], *, with_secret: bool = False) -> dict[str, Any]:
    out = {
        "id": e["id"],
        "name": e["name"],
        "url": e["url"],
        "events": e["events"],
        "enabled": e["enabled"],
        "created_at": e["created_at"],
        "secret_hint": "whsec_…" + e["secret"][-4:],
    }
    if with_secret:
        out["secret"] = e["secret"]
    return out


async def _require_webhook(endpoint_id: int) -> dict[str, Any]:
    endpoint = await db_client.hq_get_webhook(endpoint_id)
    if not endpoint:
        raise HTTPException(status_code=404, detail="Webhook not found")
    return endpoint


@router.get("/webhooks/event-types")
async def webhook_event_types(_: HqPrincipal = Depends(require("webhooks:manage"))):
    return list(EVENT_TYPES)


@router.get("/webhooks/deliveries")
async def webhook_deliveries(
    endpoint_id: int | None = None,
    status: str | None = None,
    limit: int = Query(50, le=200),
    _: HqPrincipal = Depends(require("webhooks:manage")),
):
    return await db_client.hq_list_deliveries(endpoint_id, status, limit)


@router.get("/webhooks")
async def list_webhooks(_: HqPrincipal = Depends(require("webhooks:manage"))):
    return [_endpoint_dict(e) for e in await db_client.hq_list_webhooks()]


@router.post("/webhooks")
async def create_webhook(
    body: WebhookBody, principal: HqPrincipal = Depends(require("webhooks:manage"))
):
    try:
        validate_webhook_url(body.url)
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))
    events = _check_events(body.events)
    endpoint = await db_client.hq_create_webhook(
        name=body.name,
        url=body.url,
        secret=new_secret(),
        events=events,
        enabled=body.enabled,
        created_by_user_id=principal.user.id,
    )
    result = _endpoint_dict(
        endpoint, with_secret=True
    )  # the only time the secret is shown
    await service.audit(
        principal.user,
        "webhook.created",
        "webhook",
        result["id"],
        {"url": body.url, "events": events},
    )
    return result


@router.patch("/webhooks/{endpoint_id}")
async def update_webhook(
    endpoint_id: int,
    body: WebhookBody,
    principal: HqPrincipal = Depends(require("webhooks:manage")),
):
    await _require_webhook(endpoint_id)
    try:
        validate_webhook_url(body.url)
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))
    events = _check_events(body.events)
    endpoint = await db_client.hq_update_webhook(
        endpoint_id, name=body.name, url=body.url, events=events, enabled=body.enabled
    )
    await service.audit(
        principal.user,
        "webhook.updated",
        "webhook",
        endpoint_id,
        {"url": body.url, "events": events, "enabled": body.enabled},
    )
    return _endpoint_dict(endpoint)


@router.post("/webhooks/{endpoint_id}/rotate-secret")
async def rotate_webhook_secret(
    endpoint_id: int, principal: HqPrincipal = Depends(require("webhooks:manage"))
):
    await _require_webhook(endpoint_id)
    endpoint = await db_client.hq_update_webhook(endpoint_id, secret=new_secret())
    await service.audit(
        principal.user, "webhook.secret_rotated", "webhook", endpoint_id
    )
    return _endpoint_dict(endpoint, with_secret=True)


@router.delete("/webhooks/{endpoint_id}")
async def delete_webhook(
    endpoint_id: int, principal: HqPrincipal = Depends(require("webhooks:manage"))
):
    await _require_webhook(endpoint_id)
    # Disabled endpoints are never called; delivery history is kept.
    await db_client.hq_update_webhook(endpoint_id, enabled=False)
    await service.audit(principal.user, "webhook.disabled", "webhook", endpoint_id)
    return {"ok": True}


@router.post("/webhooks/{endpoint_id}/test")
async def test_webhook(
    endpoint_id: int, principal: HqPrincipal = Depends(require("webhooks:manage"))
):
    await _require_webhook(endpoint_id)
    # Delivered only to this endpoint, whatever event types it subscribed to.
    event_id = await publish_event(
        "webhook.test",
        None,
        {"message": "Webhook test from Z Cloud Voice HQ"},
        only_endpoint_id=endpoint_id,
    )
    return {"event_id": event_id}
