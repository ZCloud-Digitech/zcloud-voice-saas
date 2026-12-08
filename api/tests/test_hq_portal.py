"""Z Cloud Voice HQ: super admins, partner invites with roles, tenant control, demo requests,
event bus + signed webhooks. Runs against the migrated test database."""

import json
import os
import uuid
from datetime import UTC, datetime, timedelta
from urllib.parse import parse_qs, urlparse

import httpx
import pytest

from api import constants
from api.db import db_client
from api.hq import events, google, mailer, service
from api.hq.billing_watch import emit_billing_expiring, emit_quota_low
from api.hq.permissions import (
    BILLING_ONLY,
    FULL_ADMIN,
    SUPER_ADMIN,
    SUPPORT_READONLY,
    has_permission,
)
from api.services.quota_service import authorize_workflow_run_start

pytestmark = pytest.mark.asyncio

SUPER_EMAILS = ["zclouddigitech@gmail.com", "shameertmdevop@gmail.com"]


def uniq(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4().hex[:10]}"


@pytest.fixture
async def hq(setup_test_database, monkeypatch):
    """Bootstrap super admins, disable real ARQ/SMTP/network, record enqueued deliveries."""
    from api.app import app

    enqueued: list[tuple[int, float | None]] = []

    async def fake_enqueue(delivery_id, defer_seconds=None):
        enqueued.append((delivery_id, defer_seconds))

    monkeypatch.setattr(events, "_enqueue_delivery", fake_enqueue)
    monkeypatch.setattr(constants, "SMTP_HOST", "")
    monkeypatch.setattr(constants, "GOOGLE_CLIENT_ID", "test-client-id")
    monkeypatch.setattr(constants, "GOOGLE_CLIENT_SECRET", "test-client-secret")
    monkeypatch.setenv("HQ_WEBHOOK_ALLOW_PRIVATE", "true")
    events.clear_subscribers()
    await service.ensure_super_admins()
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        client.enqueued = enqueued  # type: ignore[attr-defined]
        yield client


async def super_headers(email=SUPER_EMAILS[0], password="a-very-long-password-1"):
    await service.set_user_password(email, password)
    user, admin = await service.authenticate_admin_password(email, password)
    from api.utils.auth import create_jwt_token

    return {"Authorization": f"Bearer {create_jwt_token(user.id, user.email)}"}


async def partner_headers(hq, super_h, role, email=None):
    """Invite + accept a partner through the real API; returns (headers, email)."""
    email = email or f"{uniq('partner')}@example.com"
    r = await hq.post("/api/v1/hq/partners/invites", json={"email": email, "role": role}, headers=super_h)
    assert r.status_code == 200, r.text
    link = r.json()["activation_url"]
    token = link.rsplit("/", 1)[1]
    acc = await hq.post(f"/api/v1/hq/invites/{token}/accept", json={"password": "partner-password-123"})
    assert acc.status_code == 200, acc.text
    return {"Authorization": f"Bearer {acc.json()['token']}"}, email


# --------------------------------------------------------------------------- permissions


async def test_permission_matrix():
    assert has_permission(SUPER_ADMIN, "partners:manage")
    assert not has_permission(FULL_ADMIN, "partners:manage") and has_permission(FULL_ADMIN, "clients:write")
    assert has_permission(BILLING_ONLY, "billing:write") and not has_permission(BILLING_ONLY, "clients:write")
    assert not has_permission(BILLING_ONLY, "calls:read")
    assert has_permission(SUPPORT_READONLY, "calls:read") and not has_permission(SUPPORT_READONLY, "billing:write")
    assert not has_permission(SUPPORT_READONLY, "demo:write") and not has_permission(None, "clients:read")


# --------------------------------------------------------------------------- super admins


async def test_both_super_admins_exist_and_can_use_a_password(hq):
    for email in SUPER_EMAILS:
        user = await db_client.get_user_by_email(email)
        admin = await db_client.hq_get_admin_by_user_id(user.id)
        assert admin["role"] == SUPER_ADMIN and user.is_superuser
        headers = await super_headers(email)
        me = await hq.get("/api/v1/hq/auth/me", headers=headers)
        assert me.status_code == 200 and me.json()["role"] == SUPER_ADMIN
    # idempotent
    again = await service.ensure_super_admins()
    assert again == SUPER_EMAILS


async def test_password_login_rejects_wrong_password_and_non_admins(hq):
    await service.set_user_password(SUPER_EMAILS[0], "a-very-long-password-1")
    ok = await hq.post("/api/v1/hq/auth/login", json={"email": SUPER_EMAILS[0], "password": "a-very-long-password-1"})
    assert ok.status_code == 200 and ok.json()["role"] == SUPER_ADMIN and "partners:manage" in ok.json()["permissions"]
    bad = await hq.post("/api/v1/hq/auth/login", json={"email": SUPER_EMAILS[0], "password": "wrong-password-xx"})
    assert bad.status_code == 401
    # a normal customer account with a password is not an admin: same generic error
    email = f"{uniq('customer')}@example.com"
    from api.utils.auth import hash_password

    await db_client.create_user_with_email(email=email, password_hash=hash_password("customer-password-1"))
    cust = await hq.post("/api/v1/hq/auth/login", json={"email": email, "password": "customer-password-1"})
    assert cust.status_code == 401 and cust.json()["detail"] == bad.json()["detail"]


async def test_non_admins_get_404_on_every_hq_route(hq):
    email = f"{uniq('customer')}@example.com"
    from api.utils.auth import create_jwt_token, hash_password

    user = await db_client.create_user_with_email(email=email, password_hash=hash_password("customer-password-1"))
    headers = {"Authorization": f"Bearer {create_jwt_token(user.id, email)}"}
    for path in ("/organizations", "/summary", "/calls", "/webhooks", "/partners", "/auth/me", "/audit"):
        assert (await hq.get(f"/api/v1/hq{path}", headers=headers)).status_code == 404, path
    assert (await hq.get("/api/v1/hq/organizations")).status_code == 404  # no token at all


# --------------------------------------------------------------------------- Google


def _google_state_and_url():
    state, challenge = google.new_state()
    return state, challenge


async def test_google_start_redirects_with_pkce(hq):
    r = await hq.get("/api/v1/hq/auth/google/start", follow_redirects=False)
    assert r.status_code == 302
    url = urlparse(r.headers["location"])
    q = parse_qs(url.query)
    assert url.netloc == "accounts.google.com" and q["code_challenge_method"] == ["S256"] and q["state"]
    assert q["redirect_uri"][0].endswith("/api/v1/hq/auth/google/callback")


async def test_google_login_only_for_admins_with_verified_email(hq, monkeypatch):
    async def exchange(code, verifier):
        return "token"

    profiles = {}

    async def userinfo(token):
        return profiles["current"]

    monkeypatch.setitem(google.google_deps, "exchange", exchange)
    monkeypatch.setitem(google.google_deps, "userinfo", userinfo)

    async def callback(profile, state=None):
        profiles["current"] = profile
        state = state or google.new_state()[0]
        r = await hq.get("/api/v1/hq/auth/google/callback", params={"code": "c", "state": state}, follow_redirects=False)
        return r.headers["location"]

    ok = await callback({"sub": "1", "email": SUPER_EMAILS[1], "email_verified": True})
    assert "/hq-admin/login#token=" in ok
    token = ok.split("#token=")[1]
    me = await hq.get("/api/v1/hq/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert me.status_code == 200 and me.json()["email"] == SUPER_EMAILS[1]

    stranger = await callback({"sub": "2", "email": f"{uniq('x')}@gmail.com", "email_verified": True})
    assert stranger.endswith("#error=not_authorized")
    unverified = await callback({"sub": "3", "email": SUPER_EMAILS[0], "email_verified": False})
    assert unverified.endswith("#error=google_email_unverified")
    bad_state = await callback({"sub": "1", "email": SUPER_EMAILS[0], "email_verified": True}, state="forged")
    assert bad_state.endswith("#error=google_state_invalid")


async def test_google_activates_an_invited_partner_only_with_the_invited_address(hq, monkeypatch):
    sh = await super_headers()
    email = f"{uniq('gpartner')}@example.com"
    r = await hq.post("/api/v1/hq/partners/invites", json={"email": email, "role": SUPPORT_READONLY}, headers=sh)
    token = r.json()["activation_url"].rsplit("/", 1)[1]

    async def exchange(code, verifier):
        return "t"

    holder = {}

    async def userinfo(t):
        return holder["p"]

    monkeypatch.setitem(google.google_deps, "exchange", exchange)
    monkeypatch.setitem(google.google_deps, "userinfo", userinfo)
    state, _ = google.new_state(invite_token=token)

    holder["p"] = {"sub": "9", "email": f"{uniq('other')}@gmail.com", "email_verified": True}
    wrong = await hq.get("/api/v1/hq/auth/google/callback", params={"code": "c", "state": state}, follow_redirects=False)
    assert wrong.headers["location"].endswith("#error=not_authorized") or "error=invite_invalid" in wrong.headers["location"]

    holder["p"] = {"sub": "9", "email": email, "email_verified": True}
    good = await hq.get("/api/v1/hq/auth/google/callback", params={"code": "c", "state": state}, follow_redirects=False)
    assert "#token=" in good.headers["location"]
    user = await db_client.get_user_by_email(email)
    assert (await db_client.hq_get_admin_by_user_id(user.id))["role"] == SUPPORT_READONLY
    # single use
    again = await hq.get("/api/v1/hq/auth/google/callback", params={"code": "c", "state": state}, follow_redirects=False)
    assert "#token=" in again.headers["location"]  # now a normal admin sign-in, not a second activation
    assert (await hq.get(f"/api/v1/hq/invites/{token}")).status_code == 404


# --------------------------------------------------------------------------- partner invites


async def test_partner_invite_lifecycle_and_role_permissions(hq):
    sh = await super_headers()
    r = await hq.post("/api/v1/hq/partners/invites", json={"email": f"{uniq('p')}@example.com", "role": "SUPER_ADMIN"}, headers=sh)
    assert r.status_code == 400  # SUPER_ADMIN is never invitable

    email = f"{uniq('billing')}@example.com"
    r = await hq.post("/api/v1/hq/partners/invites", json={"email": email, "role": BILLING_ONLY}, headers=sh)
    body = r.json()
    assert body["email_sent"] is False and body["activation_url"], "no SMTP: link is shown to the inviter, no false 'sent'"
    token = body["activation_url"].rsplit("/", 1)[1]

    # the raw token is never stored
    stored = await db_client.hq_list_invites()
    assert all(token not in json.dumps(i, default=str) for i in stored)

    info = await hq.get(f"/api/v1/hq/invites/{token}")
    assert info.json()["email"] == email and info.json()["role"] == BILLING_ONLY

    weak = await hq.post(f"/api/v1/hq/invites/{token}/accept", json={"password": "short"})
    assert weak.status_code == 422
    acc = await hq.post(f"/api/v1/hq/invites/{token}/accept", json={"password": "billing-password-1"})
    assert acc.status_code == 200 and acc.json()["role"] == BILLING_ONLY
    assert (await hq.post(f"/api/v1/hq/invites/{token}/accept", json={"password": "billing-password-1"})).status_code == 404
    login = await hq.post("/api/v1/hq/auth/login", json={"email": email, "password": "billing-password-1"})
    assert login.status_code == 200

    bh = {"Authorization": f"Bearer {acc.json()['token']}"}
    assert (await hq.get("/api/v1/hq/organizations", headers=bh)).status_code == 200  # clients:read
    assert (await hq.get("/api/v1/hq/calls", headers=bh)).status_code == 403  # no calls:read
    assert (await hq.post("/api/v1/hq/partners/invites", json={"email": "z@example.com", "role": FULL_ADMIN}, headers=bh)).status_code == 403
    assert (await hq.post("/api/v1/hq/organizations/1/suspend", json={"reason": "nope nope"}, headers=bh)).status_code == 403


async def test_expired_and_revoked_invites_are_refused(hq):
    sh = await super_headers()
    r = await hq.post("/api/v1/hq/partners/invites", json={"email": f"{uniq('rv')}@example.com", "role": SUPPORT_READONLY}, headers=sh)
    token = r.json()["activation_url"].rsplit("/", 1)[1]
    assert (await hq.delete(f"/api/v1/hq/partners/invites/{r.json()['id']}", headers=sh)).status_code == 200
    assert (await hq.get(f"/api/v1/hq/invites/{token}")).status_code == 404

    r2 = await hq.post("/api/v1/hq/partners/invites", json={"email": f"{uniq('ex')}@example.com", "role": SUPPORT_READONLY}, headers=sh)
    token2 = r2.json()["activation_url"].rsplit("/", 1)[1]
    invite = await db_client.hq_get_invite_by_hash(service._hash_token(token2))
    # age it past its expiry
    async with db_client.async_session() as session:
        from api.db.models import HqInviteModel

        row = await session.get(HqInviteModel, invite["id"])
        row.expires_at = datetime.now(UTC) - timedelta(minutes=1)
        await session.commit()
    assert (await hq.get(f"/api/v1/hq/invites/{token2}")).status_code == 404


async def test_invite_email_is_sent_when_smtp_is_configured(hq, monkeypatch):
    sent = []
    monkeypatch.setattr(constants, "SMTP_HOST", "smtp.test")
    monkeypatch.setattr(constants, "SMTP_FROM", "no-reply@zcloud.test")
    monkeypatch.setitem(mailer.mail_deps, "send", lambda to, subject, text, html: sent.append((to, subject, text)))
    sh = await super_headers()
    email = f"{uniq('mail')}@example.com"
    r = await hq.post("/api/v1/hq/partners/invites", json={"email": email, "role": FULL_ADMIN}, headers=sh)
    assert r.json()["email_sent"] is True and r.json()["activation_url"] is None
    assert sent and sent[0][0] == email and "/hq-admin/accept-invite/" in sent[0][2]

    def boom(*a):
        raise OSError("smtp down")

    monkeypatch.setitem(mailer.mail_deps, "send", boom)
    r = await hq.post("/api/v1/hq/partners/invites", json={"email": f"{uniq('m2')}@example.com", "role": FULL_ADMIN}, headers=sh)
    assert r.json()["email_sent"] is False and r.json()["activation_url"] and "smtp down" in r.json()["email_error"]


# --------------------------------------------------------------------------- tenant control


async def test_onboard_suspend_activate_assign_plan(hq):
    sh = await super_headers()
    owner = f"{uniq('owner')}@example.com"
    r = await hq.post(
        "/api/v1/hq/organizations",
        json={"business_name": "Acme Dental", "owner_email": owner, "plan_name": "Starter", "monthly_minutes_quota": 500},
        headers=sh,
    )
    assert r.status_code == 200, r.text
    org_id = r.json()["organization_id"]
    link = r.json()["activation_url"]
    detail = (await hq.get(f"/api/v1/hq/organizations/{org_id}", headers=sh)).json()
    assert detail["account_status"] == "ACTIVE" and detail["plan_name"] == "Starter" and detail["owner_email"] == owner
    assert (await hq.post("/api/v1/hq/organizations", json={"business_name": "Dup", "owner_email": owner}, headers=sh)).status_code == 409

    # the owner activates their account with a password and belongs to the new org
    token = link.rsplit("/", 1)[1]
    acc = await hq.post(f"/api/v1/hq/invites/{token}/accept", json={"password": "owner-password-123"})
    assert acc.json()["kind"] == "CLIENT_OWNER"
    owner_user = await db_client.get_user_by_email(owner)
    assert owner_user.selected_organization_id == org_id

    # suspend blocks starting calls; reason required
    assert (await hq.post(f"/api/v1/hq/organizations/{org_id}/suspend", json={"reason": "  "}, headers=sh)).status_code == 422
    s = await hq.post(f"/api/v1/hq/organizations/{org_id}/suspend", json={"reason": "Unpaid invoice"}, headers=sh)
    assert s.json()["account_status"] == "SUSPENDED"
    denied = await authorize_workflow_run_start(workflow_id=1, organization_id=org_id)
    assert denied.has_quota is False and denied.error_code == "organization_suspended" and denied.status_code == 403

    a = await hq.post(f"/api/v1/hq/organizations/{org_id}/activate", headers=sh)
    assert a.json()["account_status"] == "ACTIVE"
    after = await authorize_workflow_run_start(workflow_id=999999, organization_id=org_id)
    assert after.error_code != "organization_suspended"  # no longer blocked by HQ

    expires = (datetime.now(UTC) + timedelta(days=30)).isoformat()
    p = await hq.put(
        f"/api/v1/hq/organizations/{org_id}/plan",
        json={"plan_name": "Growth", "monthly_minutes_quota": 2000, "plan_expires_at": expires},
        headers=sh,
    )
    assert p.json()["plan_name"] == "Growth" and p.json()["monthly_minutes_quota"] == 2000

    actions = [a["action"] for a in (await hq.get("/api/v1/hq/audit", headers=sh)).json()]
    for expected in ("organization.onboarded", "organization.suspended", "organization.activated", "organization.plan_assigned"):
        assert expected in actions


async def test_support_readonly_cannot_change_clients_but_can_read(hq):
    sh = await super_headers()
    ph, _ = await partner_headers(hq, sh, SUPPORT_READONLY)
    assert (await hq.get("/api/v1/hq/organizations", headers=ph)).status_code == 200
    assert (await hq.get("/api/v1/hq/calls", headers=ph)).status_code == 200
    assert (await hq.get("/api/v1/hq/demo-requests", headers=ph)).status_code == 200
    assert (await hq.post("/api/v1/hq/organizations", json={"business_name": "No", "owner_email": "n@example.com"}, headers=ph)).status_code == 403
    assert (await hq.put("/api/v1/hq/organizations/1/plan", json={"plan_name": "x"}, headers=ph)).status_code == 403
    assert (await hq.get("/api/v1/hq/webhooks", headers=ph)).status_code == 403
    assert (await hq.get("/api/v1/hq/partners", headers=ph)).status_code == 403


async def test_full_admin_manages_clients_but_not_partners(hq):
    sh = await super_headers()
    fh, _ = await partner_headers(hq, sh, FULL_ADMIN)
    r = await hq.post("/api/v1/hq/organizations", json={"business_name": "Full Co", "owner_email": f"{uniq('f')}@example.com"}, headers=fh)
    assert r.status_code == 200
    assert (await hq.get("/api/v1/hq/partners", headers=fh)).status_code == 403
    assert (await hq.post("/api/v1/hq/partners/invites", json={"email": "q@example.com", "role": FULL_ADMIN}, headers=fh)).status_code == 403


async def test_super_admin_can_disable_a_partner_but_not_a_super_admin(hq):
    sh = await super_headers()
    ph, email = await partner_headers(hq, sh, SUPPORT_READONLY)
    partners = (await hq.get("/api/v1/hq/partners", headers=sh)).json()
    mine = next(p for p in partners if p["email"] == email)
    assert (await hq.patch(f"/api/v1/hq/partners/{mine['id']}", json={"status": "DISABLED"}, headers=sh)).status_code == 200
    assert (await hq.get("/api/v1/hq/auth/me", headers=ph)).status_code == 404  # no longer an admin
    boss = next(p for p in partners if p["email"] == SUPER_EMAILS[0])
    assert (await hq.patch(f"/api/v1/hq/partners/{boss['id']}", json={"status": "DISABLED"}, headers=sh)).status_code == 403


# --------------------------------------------------------------------------- demo requests


async def test_demo_requests_public_submit_dedupe_honeypot_and_hq_handling(hq):
    sh = await super_headers()
    email = f"{uniq('lead')}@example.com"
    ok = await hq.post("/api/v1/public/demo-requests", json={"name": "Priya", "email": email, "company": "Clinic", "country": "IN"})
    assert ok.status_code == 200
    dup = await hq.post("/api/v1/public/demo-requests", json={"name": "Priya", "email": email})
    assert dup.status_code == 429
    bot = await hq.post("/api/v1/public/demo-requests", json={"name": "Bot", "email": f"{uniq('bot')}@example.com", "website": "http://spam"})
    assert bot.status_code == 200
    listed = (await hq.get("/api/v1/hq/demo-requests", headers=sh)).json()
    assert any(d["email"] == email for d in listed) and not any(d["name"] == "Bot" for d in listed)
    mine = next(d for d in listed if d["email"] == email)
    assert (await hq.patch(f"/api/v1/hq/demo-requests/{mine['id']}", json={"status": "BOGUS"}, headers=sh)).status_code == 400
    assert (await hq.patch(f"/api/v1/hq/demo-requests/{mine['id']}", json={"status": "CONTACTED"}, headers=sh)).json()["status"] == "CONTACTED"
    sup, _ = await partner_headers(hq, sh, SUPPORT_READONLY)
    assert (await hq.patch(f"/api/v1/hq/demo-requests/{mine['id']}", json={"status": "CONVERTED"}, headers=sup)).status_code == 403


# --------------------------------------------------------------------------- events + webhooks


async def _make_endpoint(hq, sh, events_=None, url="http://127.0.0.1:9/hook"):
    r = await hq.post("/api/v1/hq/webhooks", json={"name": uniq("n8n"), "url": url, "events": events_ or ["*"]}, headers=sh)
    assert r.status_code == 200, r.text
    return r.json()


async def test_webhook_registry_validation_and_secret_shown_once(hq, monkeypatch):
    sh = await super_headers()
    ep = await _make_endpoint(hq, sh)
    assert ep["secret"].startswith("whsec_") and len(ep["secret"]) > 30
    listed = (await hq.get("/api/v1/hq/webhooks", headers=sh)).json()
    assert all("secret" not in e for e in listed) and any(e["id"] == ep["id"] for e in listed)
    bad_event = await hq.post("/api/v1/hq/webhooks", json={"name": "x", "url": "http://127.0.0.1:9/h", "events": ["nope.event"]}, headers=sh)
    assert bad_event.status_code == 422
    bad_scheme = await hq.post("/api/v1/hq/webhooks", json={"name": "x", "url": "ftp://example.com/h"}, headers=sh)
    assert bad_scheme.status_code == 422
    monkeypatch.setenv("HQ_WEBHOOK_ALLOW_PRIVATE", "false")
    ssrf = await hq.post("/api/v1/hq/webhooks", json={"name": "x", "url": "http://127.0.0.1:5678/webhook"}, headers=sh)
    assert ssrf.status_code == 422 and "public" in ssrf.json()["detail"]
    local = await hq.post("/api/v1/hq/webhooks", json={"name": "x", "url": "http://localhost:5678/webhook"}, headers=sh)
    assert local.status_code == 422
    rot = await hq.post(f"/api/v1/hq/webhooks/{ep['id']}/rotate-secret", headers=sh)
    assert rot.json()["secret"] != ep["secret"]


async def test_events_fan_out_only_to_subscribed_enabled_endpoints(hq):
    sh = await super_headers()
    only_demo = await _make_endpoint(hq, sh, ["demo.requested"])
    everything = await _make_endpoint(hq, sh, ["*"])
    disabled = await _make_endpoint(hq, sh, ["*"])
    await hq.delete(f"/api/v1/hq/webhooks/{disabled['id']}", headers=sh)

    event_id = await events.publish_event("call.completed", None, {"workflow_run_id": 1, "duration_seconds": 42})
    assert event_id
    deliveries = await db_client.hq_list_deliveries(None, None, 200)
    ours = {only_demo["name"], everything["name"], disabled["name"]}  # DB is shared across tests
    mine = [d for d in deliveries if d["event_id"] == event_id and d["endpoint"] in ours]
    assert {d["endpoint"] for d in mine} == {everything["name"]}  # not the demo-only, not the disabled one
    assert all(d["status"] == "PENDING" for d in mine)
    assert len(hq.enqueued) >= 1


async def test_delivery_is_signed_verifiable_and_marked_success(hq):
    sh = await super_headers()
    ep = await _make_endpoint(hq, sh, ["tenant.onboarded"])
    event_id = await events.publish_event("tenant.onboarded", 123, {"business_name": "Acme"})
    delivery = next(d for d in await db_client.hq_list_deliveries(ep["id"], None, 10) if d["event_id"] == event_id)

    captured = {}

    async def ok_post(url, body, headers, timeout):
        captured.update(url=url, body=body, headers=headers)
        return 200, "ok"

    assert await events.deliver_delivery(delivery["id"], http_post=ok_post) == "SUCCESS"
    assert captured["url"] == ep["url"]
    h = captured["headers"]
    assert h["X-ZCloud-Event"] == "tenant.onboarded" and h["X-ZCloud-Delivery"] == str(delivery["id"])
    body = json.loads(captured["body"])
    assert body["type"] == "tenant.onboarded" and body["organization_id"] == 123 and body["data"]["business_name"] == "Acme" and body["id"] == event_id

    ts = int(h["X-ZCloud-Timestamp"])
    assert events.verify_signature(ep["secret"], ts, captured["body"], h["X-ZCloud-Signature"])
    assert not events.verify_signature("whsec_wrong", ts, captured["body"], h["X-ZCloud-Signature"])
    assert not events.verify_signature(ep["secret"], ts, captured["body"] + " ", h["X-ZCloud-Signature"])  # tampered body
    old = ts - 3600
    assert not events.verify_signature(ep["secret"], old, captured["body"], events.sign_payload(ep["secret"], old, captured["body"]))  # replay
    # already delivered: a second attempt does nothing
    assert await events.deliver_delivery(delivery["id"], http_post=ok_post) == "SKIPPED"


async def test_failed_deliveries_retry_with_backoff_then_give_up(hq):
    sh = await super_headers()
    ep = await _make_endpoint(hq, sh, ["demo.requested"])
    event_id = await events.publish_event("demo.requested", None, {"name": "x"})
    delivery = next(d for d in await db_client.hq_list_deliveries(ep["id"], None, 10) if d["event_id"] == event_id)
    hq.enqueued.clear()

    async def down(url, body, headers, timeout):
        return 503, "unavailable"

    now = datetime.now(UTC)
    assert await events.deliver_delivery(delivery["id"], http_post=down, now=now) == "PENDING"
    row = next(d for d in await db_client.hq_list_deliveries(ep["id"], None, 10) if d["id"] == delivery["id"])
    assert row["attempts"] == 1 and row["response_status"] == 503 and row["last_error"] == "HTTP 503"
    assert (row["next_attempt_at"] - now).total_seconds() == pytest.approx(events.RETRY_DELAYS[0], abs=1)
    assert hq.enqueued and hq.enqueued[-1] == (delivery["id"], events.RETRY_DELAYS[0])

    async def boom(url, body, headers, timeout):
        raise TimeoutError("timed out")

    for attempt in range(2, events.MAX_ATTEMPTS + 1):
        result = await events.deliver_delivery(delivery["id"], http_post=boom, now=now)
    assert result == "FAILED"
    final = next(d for d in await db_client.hq_list_deliveries(ep["id"], None, 10) if d["id"] == delivery["id"])
    assert final["attempts"] == events.MAX_ATTEMPTS and final["status"] == "FAILED" and "TimeoutError" in final["last_error"]
    assert await events.deliver_delivery(delivery["id"], http_post=boom) == "SKIPPED"  # gave up for good


async def test_sweeper_requeues_due_deliveries(hq):
    sh = await super_headers()
    ep = await _make_endpoint(hq, sh, ["api.quota_low"])
    event_id = await events.publish_event("api.quota_low", 5, {"percent_used": 91})
    delivery = next(d for d in await db_client.hq_list_deliveries(ep["id"], None, 10) if d["event_id"] == event_id)
    hq.enqueued.clear()
    assert await events.sweep_due_deliveries(limit=100000) >= 1  # shared DB holds older rows
    assert any(d_id == delivery["id"] for d_id, _ in hq.enqueued)


async def test_test_endpoint_goes_only_to_that_endpoint(hq):
    sh = await super_headers()
    a = await _make_endpoint(hq, sh, ["demo.requested"])
    b = await _make_endpoint(hq, sh, ["*"])
    r = await hq.post(f"/api/v1/hq/webhooks/{a['id']}/test", headers=sh)
    event_id = r.json()["event_id"]
    deliveries = [d for d in await db_client.hq_list_deliveries(None, None, 200) if d["event_id"] == event_id]
    assert [d["endpoint"] for d in deliveries] == [a["name"]]
    assert all(d["endpoint"] != b["name"] for d in deliveries)


async def test_publishing_never_breaks_business_code(hq, monkeypatch):
    async def broken(*a, **k):
        raise RuntimeError("db down")

    monkeypatch.setattr(db_client, "hq_insert_event", broken)
    assert await events.publish_event("call.completed", 1, {}) is None  # swallowed, not raised

    async def bad_sub(event):
        raise ValueError("subscriber bug")

    monkeypatch.undo()
    events.subscribe("tenant.onboarded", bad_sub)
    got = []

    async def good_sub(event):
        got.append(event["type"])

    events.subscribe("*", good_sub)
    assert await events.publish_event("tenant.onboarded", 7, {}) is not None
    assert got == ["tenant.onboarded"]  # in-process subscribers run even if a sibling fails


async def test_signup_and_hq_onboarding_publish_tenant_onboarded(hq):
    seen = []

    async def sub(event):
        seen.append(event)

    events.subscribe("tenant.onboarded", sub)
    email = f"{uniq('signup')}@example.com"
    r = await hq.post("/api/v1/auth/signup", json={"email": email, "password": "signup-password-1", "name": "Self Serve"})
    assert r.status_code == 200, r.text
    assert any(e["data"].get("source") == "self_signup" and e["data"]["owner_email"] == email for e in seen)


async def test_billing_watch_emits_expiring_once(hq):
    sh = await super_headers()
    owner = f"{uniq('exp')}@example.com"
    r = await hq.post(
        "/api/v1/hq/organizations",
        json={"business_name": "Expiring Co", "owner_email": owner, "plan_name": "Starter",
              "plan_expires_at": (datetime.now(UTC) + timedelta(days=3)).isoformat()},
        headers=sh,
    )
    org_id = r.json()["organization_id"]
    first = await emit_billing_expiring()
    second = await emit_billing_expiring()
    assert first >= 1 and second == 0  # once per expiry date
    assert await db_client.hq_event_exists("billing.expiring", org_id, "plan_expires_at", (await db_client.hq_list_organizations(q=None, status=None, limit=1, offset=0, org_id=org_id))[0]["plan_expires_at"].isoformat())


async def test_quota_low_event_at_80_percent_once_per_month(hq):
    sh = await super_headers()
    r = await hq.post(
        "/api/v1/hq/organizations",
        json={"business_name": "Quota Co", "owner_email": f"{uniq('q')}@example.com", "plan_name": "Tiny", "monthly_minutes_quota": 10},
        headers=sh,
    )
    org_id = r.json()["organization_id"]
    assert await emit_quota_low() == 0  # no usage yet
    async with db_client.async_session() as session:
        from api.db.models import WorkflowModel, WorkflowRunModel

        wf = WorkflowModel(name="q", organization_id=org_id, workflow_definition={})
        session.add(wf)
        await session.flush()
        session.add(
            WorkflowRunModel(name="run", workflow_id=wf.id, mode="webrtc", usage_info={"call_duration_seconds": 9 * 60})
        )
        await session.commit()
    assert await emit_quota_low() >= 1
    assert await emit_quota_low() == 0
    summary = (await hq.get("/api/v1/hq/organizations", params={"q": "Quota"}, headers=sh)).json()
    calls = (await hq.get("/api/v1/hq/calls", params={"organization_id": org_id}, headers=sh)).json()
    assert len(calls) == 1 and calls[0]["duration_seconds"] == 540
    assert isinstance(summary, list)
    assert (await hq.get("/api/v1/hq/summary", headers=sh)).json()["organizations"] >= 1
