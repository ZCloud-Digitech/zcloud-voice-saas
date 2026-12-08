"""Phase 2: Razorpay billing gate + HQ-configurable plans, WhatsApp OTP auth, welcome e-mail."""

import hashlib
import hmac
import json
import uuid
from datetime import UTC, datetime, timedelta

import httpx
import pytest

from api import constants
from api.auth_phone import service as phone_service
from api.auth_phone import whatsapp
from api.billing import emails, razorpay, service as billing_service
from api.db import db_client
from api.hq import events, mailer, service
from api.utils.auth import create_jwt_token, verify_password

pytestmark = pytest.mark.asyncio

SUPER = "zclouddigitech@gmail.com"
# The test database is shared by the whole suite and other tests use small fixed organization ids,
# so every organization these tests make non-ACTIVE is put back to ACTIVE afterwards.
_touched_orgs: list[int] = []


def uniq(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4().hex[:10]}"


@pytest.fixture
async def api(setup_test_database, monkeypatch):
    from api.app import app

    async def fake_enqueue(delivery_id, defer_seconds=None):
        return None

    monkeypatch.setattr(events, "_enqueue_delivery", fake_enqueue)
    monkeypatch.setattr(constants, "SMTP_HOST", "")
    monkeypatch.setattr(constants, "RAZORPAY_KEY_ID", "rzp_test_key")
    monkeypatch.setattr(constants, "RAZORPAY_KEY_SECRET", "rzp_test_secret")
    monkeypatch.setattr(constants, "RAZORPAY_WEBHOOK_SECRET", "whsec_test")
    events.clear_subscribers()
    await service.ensure_super_admins()
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        yield client
    events.clear_subscribers()
    while _touched_orgs:
        await db_client.hq_update_organization(
            _touched_orgs.pop(), account_status="ACTIVE", suspended_reason=None, suspended_at=None, assigned_plan_id=None
        )


async def make_client_user(status="PENDING", email=None, plan_expires_at=None):
    """A client user + organization in the given account status. Returns (headers, user, org_id)."""
    email = email or f"{uniq('client')}@example.com"
    user = await db_client.create_user_with_email(email=email, password_hash=None, name="Client")
    org, _ = await db_client.get_or_create_organization_by_provider_id(
        org_provider_id=f"org_{user.provider_id}", user_id=user.id
    )
    await db_client.add_user_to_organization(user.id, org.id)
    await db_client.update_user_selected_organization(user.id, org.id)
    await db_client.hq_update_organization(org.id, account_status=status, plan_expires_at=plan_expires_at)
    _touched_orgs.append(org.id)
    return {"Authorization": f"Bearer {create_jwt_token(user.id, email)}"}, user, org.id


async def super_headers():
    await service.set_user_password(SUPER, "a-very-long-password-1")
    user, _ = await service.authenticate_admin_password(SUPER, "a-very-long-password-1")
    return {"Authorization": f"Bearer {create_jwt_token(user.id, user.email)}"}


async def new_plan(api, h, **over):
    body = {"name": uniq("Plan"), "amount_minor": 99900, "currency": "INR", "validity_days": 30,
            "monthly_minutes_quota": 1000, **over}
    r = await api.post("/api/v1/hq/plans", json=body, headers=h)
    assert r.status_code == 200, r.text
    return r.json()


def capture_events(name="billing.activated"):
    got = []

    async def sub(event):
        got.append((event["organization_id"], event["data"]))

    events.subscribe(name, sub)
    return got


def capture_mail(monkeypatch):
    sent = []
    monkeypatch.setattr(constants, "SMTP_HOST", "smtp.test")
    monkeypatch.setattr(constants, "SMTP_FROM", "zclouddigitech@gmail.com")
    monkeypatch.setitem(mailer.mail_deps, "send", lambda to, subject, text, html: sent.append((to, subject, text, html)))
    return sent


# ------------------------------------------------------------------ billing gate


async def test_self_signup_starts_pending(api, monkeypatch):
    async def noop(*a, **k):
        return None

    monkeypatch.setattr("api.routes.auth.ensure_organization_bootstrapped", noop)
    email = f"{uniq('signup')}@example.com"
    r = await api.post("/api/v1/auth/signup", json={"email": email, "password": "long-enough-pw"})
    assert r.status_code == 200, r.text
    org_id = r.json()["user"]["organization_id"]
    _touched_orgs.append(org_id)
    assert await db_client.hq_get_org_account_status(org_id) == "PENDING"


async def test_pending_account_reaches_billing_but_cannot_create_or_launch(api):
    h, _, org_id = await make_client_user("PENDING")
    me = await api.get("/api/v1/billing/me", headers=h)
    assert me.status_code == 200 and me.json()["payment_required"] is True
    assert (await api.get("/api/v1/auth/me", headers=h)).status_code == 200

    for method, path in [
        ("post", "/api/v1/workflow/create/definition"),
        ("post", "/api/v1/workflow/create/template"),
        ("post", "/api/v1/workflow/1/duplicate"),
        ("post", "/api/v1/workflow/1/runs"),
        ("post", "/api/v1/campaign/create"),
        ("post", "/api/v1/campaign/1/start"),
        ("post", "/api/v1/campaign/1/resume"),
        ("post", "/api/v1/campaign/1/redial"),
    ]:
        r = await getattr(api, method)(path, json={}, headers=h)
        assert r.status_code == 403, (path, r.status_code, r.text)
        assert r.headers["X-ZCloud-Error"] == "billing_required"
        assert "Payment required" in r.json()["detail"]


async def test_active_account_passes_the_gate(api):
    h, _, _ = await make_client_user("ACTIVE")
    r = await api.post("/api/v1/campaign/create", json={}, headers=h)
    assert r.status_code != 403  # gate open; the empty body then fails normal validation


async def test_suspended_account_gets_suspension_message(api):
    h, _, _ = await make_client_user("SUSPENDED")
    r = await api.post("/api/v1/campaign/create", json={}, headers=h)
    assert r.status_code == 403 and r.headers["X-ZCloud-Error"] == "account_suspended"


async def test_live_calls_stay_blocked_while_pending(api):
    from api.services.quota_service import authorize_workflow_run_start

    _, _, org_id = await make_client_user("PENDING")
    result = await authorize_workflow_run_start(workflow_id=1, organization_id=org_id)
    assert result.has_quota is False and result.error_code == "organization_suspended"


# ------------------------------------------------------------------- HQ plans


async def test_plans_are_configured_in_hq_and_validated(api):
    h = await super_headers()
    plan = await new_plan(api, h, name="Starter", amount_minor=49900)
    assert plan["is_active"] and plan["amount_minor"] == 49900

    bad = await api.post("/api/v1/hq/plans", json={"name": "X1", "amount_minor": 5, "currency": "INR"}, headers=h)
    assert bad.status_code == 400  # below the minimum amount
    bad = await api.post("/api/v1/hq/plans", json={"name": "Okay", "amount_minor": 1000, "currency": "EUR"}, headers=h)
    assert bad.status_code == 400

    upd = await api.put(
        f"/api/v1/hq/plans/{plan['id']}",
        json={"name": "Starter", "amount_minor": 59900, "currency": "INR", "validity_days": 30, "is_active": False},
        headers=h,
    )
    assert upd.status_code == 200 and upd.json()["is_active"] is False
    listed = (await api.get("/api/v1/hq/plans", headers=h)).json()
    assert any(p["id"] == plan["id"] and not p["is_active"] for p in listed)
    # An inactive plan is not offered to clients.
    ch, _, _ = await make_client_user("PENDING")
    offered = (await api.get("/api/v1/billing/me", headers=ch)).json()["plans"]
    assert all(p["id"] != plan["id"] for p in offered)


async def test_plan_permissions_and_no_public_pricing(api):
    h = await super_headers()
    r = await api.post("/api/v1/hq/partners/invites", json={"email": f"{uniq('p')}@example.com", "role": "SUPPORT_READONLY"}, headers=h)
    token = r.json()["activation_url"].rsplit("/", 1)[1]
    acc = await api.post(f"/api/v1/hq/invites/{token}/accept", json={"password": "partner-password-123"})
    sh = {"Authorization": f"Bearer {acc.json()['token']}"}
    assert (await api.get("/api/v1/hq/plans", headers=sh)).status_code == 200
    assert (await api.post("/api/v1/hq/plans", json={"name": "Nope", "amount_minor": 1000}, headers=sh)).status_code == 403
    # Plans are not served without authentication.
    assert (await api.get("/api/v1/hq/plans")).status_code in (401, 403, 404)
    assert (await api.get("/api/v1/billing/me")).status_code in (401, 403)


async def test_admin_assigned_plan_restricts_what_client_can_pay(api, monkeypatch):
    h = await super_headers()
    a, b = await new_plan(api, h), await new_plan(api, h)
    ch, _, org_id = await make_client_user("PENDING")
    r = await api.put(f"/api/v1/hq/organizations/{org_id}/billing-plan", json={"plan_id": a["id"]}, headers=h)
    assert r.status_code == 200
    plans = (await api.get("/api/v1/billing/me", headers=ch)).json()["plans"]
    assert [p["id"] for p in plans] == [a["id"]]
    other = await api.post("/api/v1/billing/razorpay/create-order", json={"plan_id": b["id"]}, headers=ch)
    assert other.status_code == 403


# ------------------------------------------------------------ Razorpay create-order


async def test_create_order_uses_db_price_and_requires_configuration(api, monkeypatch):
    h = await super_headers()
    plan = await new_plan(api, h, amount_minor=123400)
    ch, _, org_id = await make_client_user("PENDING")
    seen = {}

    async def fake_create(**kw):
        seen.update(kw)
        return {"id": f"order_{uuid.uuid4().hex[:12]}"}

    monkeypatch.setattr(razorpay, "create_order", fake_create)
    r = await api.post("/api/v1/billing/razorpay/create-order", json={"plan_id": plan["id"], "amount": 1}, headers=ch)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["amount"] == 123400 and body["currency"] == "INR" and body["key_id"] == "rzp_test_key"
    assert seen["amount_minor"] == 123400 and seen["notes"]["organization_id"] == str(org_id)
    assert (await db_client.billing_get_order(body["order_id"]))["status"] == "CREATED"
    assert "rzp_test_secret" not in r.text

    monkeypatch.setattr(constants, "RAZORPAY_KEY_SECRET", "")
    off = await api.post("/api/v1/billing/razorpay/create-order", json={"plan_id": plan["id"]}, headers=ch)
    assert off.status_code == 503 and "not configured" in off.json()["detail"]


async def test_suspended_client_cannot_buy_their_way_out(api, monkeypatch):
    h = await super_headers()
    plan = await new_plan(api, h)
    ch, _, _ = await make_client_user("SUSPENDED")
    r = await api.post("/api/v1/billing/razorpay/create-order", json={"plan_id": plan["id"]}, headers=ch)
    assert r.status_code == 403


async def _order(api, monkeypatch, status="PENDING", **plan_over):
    h = await super_headers()
    plan = await new_plan(api, h, **plan_over)
    ch, user, org_id = await make_client_user(status)
    oid = f"order_{uuid.uuid4().hex[:12]}"

    async def fake_create(**kw):
        return {"id": oid}

    monkeypatch.setattr(razorpay, "create_order", fake_create)
    r = await api.post("/api/v1/billing/razorpay/create-order", json={"plan_id": plan["id"]}, headers=ch)
    assert r.status_code == 200, r.text
    return ch, user, org_id, plan, oid


def checkout_sig(order_id, payment_id, secret="rzp_test_secret"):
    return hmac.new(secret.encode(), f"{order_id}|{payment_id}".encode(), hashlib.sha256).hexdigest()


# ---------------------------------------------------- verify + webhook + activation


async def test_checkout_verify_activates_once_emails_and_publishes(api, monkeypatch):
    sent = capture_mail(monkeypatch)
    got = capture_events()
    ch, user, org_id, plan, oid = await _order(api, monkeypatch, name="Growth <b>")
    pay = "pay_" + uuid.uuid4().hex[:10]

    bad = await api.post("/api/v1/billing/razorpay/verify", headers=ch,
                         json={"razorpay_order_id": oid, "razorpay_payment_id": pay, "razorpay_signature": "0" * 64})
    assert bad.status_code == 400
    assert await db_client.hq_get_org_account_status(org_id) == "PENDING"

    good = {"razorpay_order_id": oid, "razorpay_payment_id": pay, "razorpay_signature": checkout_sig(oid, pay)}
    r = await api.post("/api/v1/billing/razorpay/verify", json=good, headers=ch)
    assert r.status_code == 200 and r.json()["account_status"] == "ACTIVE"
    again = await api.post("/api/v1/billing/razorpay/verify", json=good, headers=ch)
    assert again.status_code == 200

    org = await db_client.billing_get_org(org_id)
    assert org["plan_name"] == plan["name"] and org["monthly_minutes_quota"] == 1000
    assert org["plan_expires_at"] > datetime.now(UTC) + timedelta(days=29)
    assert [o for o in got if o[0] == org_id].__len__() == 1, "billing.activated published exactly once"
    assert got[-1][1]["source"] == "razorpay"
    mails = [m for m in sent if m[0] == user.email]
    assert len(mails) == 1, "welcome e-mail sent exactly once"
    to, subject, text, html = mails[0]
    assert "Welcome" in subject and "<html" in html and "Z Cloud Voice" in html
    assert "<b>" not in html.split("Your account is now active on")[1][:60], "plan name is HTML-escaped"
    assert (await api.get("/api/v1/billing/me", headers=ch)).json()["payment_required"] is False


async def test_verify_rejects_other_organizations_order(api, monkeypatch):
    ch, _, _, _, oid = await _order(api, monkeypatch)
    other, _, _ = await make_client_user("PENDING")
    pay = "pay_x"
    r = await api.post("/api/v1/billing/razorpay/verify", headers=other,
                       json={"razorpay_order_id": oid, "razorpay_payment_id": pay, "razorpay_signature": checkout_sig(oid, pay)})
    assert r.status_code == 404


def webhook_body(order_id, payment_id, amount, event="payment.captured"):
    return json.dumps({"event": event, "payload": {"payment": {"entity": {
        "id": payment_id, "order_id": order_id, "amount": amount, "status": "captured"}}}}).encode()


def wh_sig(body: bytes, secret="whsec_test"):
    return hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()


async def test_webhook_hmac_activation_and_replay_safety(api, monkeypatch):
    got = capture_events()
    ch, _, org_id, plan, oid = await _order(api, monkeypatch, amount_minor=77700)
    pay = "pay_" + uuid.uuid4().hex[:10]
    body = webhook_body(oid, pay, 77700)

    nosig = await api.post("/api/v1/billing/razorpay/webhook", content=body)
    assert nosig.status_code == 400
    forged = await api.post("/api/v1/billing/razorpay/webhook", content=body,
                            headers={"X-Razorpay-Signature": wh_sig(body, "wrong-secret")})
    assert forged.status_code == 400
    assert await db_client.hq_get_org_account_status(org_id) == "PENDING"

    hdr = {"X-Razorpay-Signature": wh_sig(body), "X-Razorpay-Event-Id": "evt_" + uuid.uuid4().hex[:8]}
    ok = await api.post("/api/v1/billing/razorpay/webhook", content=body, headers=hdr)
    assert ok.status_code == 200 and ok.json()["status"] == "activated"
    assert await db_client.hq_get_org_account_status(org_id) == "ACTIVE"
    replay = await api.post("/api/v1/billing/razorpay/webhook", content=body, headers=hdr)
    assert replay.status_code == 200 and replay.json()["status"] == "noop"
    assert len([g for g in got if g[0] == org_id]) == 1


async def test_webhook_amount_mismatch_and_unrelated_events_do_not_activate(api, monkeypatch):
    ch, _, org_id, plan, oid = await _order(api, monkeypatch, amount_minor=50000)
    short = webhook_body(oid, "pay_short", 100)
    r = await api.post("/api/v1/billing/razorpay/webhook", content=short, headers={"X-Razorpay-Signature": wh_sig(short)})
    assert r.json()["status"] == "noop"
    other = webhook_body(oid, "pay_f", 50000, event="payment.failed")
    r = await api.post("/api/v1/billing/razorpay/webhook", content=other, headers={"X-Razorpay-Signature": wh_sig(other)})
    assert r.json()["status"] == "ignored"
    assert await db_client.hq_get_org_account_status(org_id) == "PENDING"


async def test_webhook_unconfigured_is_truthful(api, monkeypatch):
    monkeypatch.setattr(constants, "RAZORPAY_WEBHOOK_SECRET", "")
    r = await api.post("/api/v1/billing/razorpay/webhook", content=b"{}", headers={"X-Razorpay-Signature": "x"})
    assert r.status_code == 503


async def test_payment_never_lifts_a_suspension_and_renewal_extends(api, monkeypatch):
    h = await super_headers()
    plan = await new_plan(api, h, validity_days=30)
    ch, _, org_id = await make_client_user("SUSPENDED")
    oid = "order_" + uuid.uuid4().hex[:10]
    await db_client.billing_create_order(organization_id=org_id, plan_id=plan["id"], user_id=None,
                                         razorpay_order_id=oid, amount_minor=plan["amount_minor"], currency="INR")
    settled = await billing_service.settle_payment(oid, "pay_1", amount_minor=plan["amount_minor"])
    assert settled["account_status"] == "SUSPENDED"

    future = datetime.now(UTC) + timedelta(days=10)
    _, _, org2 = await make_client_user("ACTIVE", plan_expires_at=future)
    oid2 = "order_" + uuid.uuid4().hex[:10]
    await db_client.billing_create_order(organization_id=org2, plan_id=plan["id"], user_id=None,
                                         razorpay_order_id=oid2, amount_minor=plan["amount_minor"], currency="INR")
    s2 = await billing_service.settle_payment(oid2, "pay_2", amount_minor=None)
    assert abs((s2["plan_expires_at"] - (future + timedelta(days=30))).total_seconds()) < 5


# -------------------------------------------------------- welcome e-mail via HQ


async def test_hq_onboarding_and_manual_activation_send_welcome_and_event(api, monkeypatch):
    sent = capture_mail(monkeypatch)
    got = capture_events()
    h = await super_headers()
    owner = f"{uniq('owner')}@example.com"
    r = await api.post("/api/v1/hq/organizations", headers=h,
                       json={"business_name": "Acme Dental", "owner_email": owner, "plan_name": "Pro"})
    assert r.status_code == 200, r.text
    org_id = r.json()["organization_id"]
    assert r.json()["welcome_email_sent"] is True
    welcome = [m for m in sent if m[0] == owner and "Welcome" in m[1]]
    assert len(welcome) == 1 and "Pro" in welcome[0][3]
    assert any(o == org_id and d["source"] == "hq_onboarding" for o, d in got)

    # Self-signed-up (PENDING) client activated manually by an admin is greeted once.
    ch, user, pending_org = await make_client_user("PENDING")
    sent.clear()
    act = await api.post(f"/api/v1/hq/organizations/{pending_org}/activate", headers=h)
    assert act.status_code == 200, act.text
    assert len([m for m in sent if m[0] == user.email and "Welcome" in m[1]]) == 1
    await api.post(f"/api/v1/hq/organizations/{pending_org}/activate", headers=h)
    assert len([m for m in sent if m[0] == user.email and "Welcome" in m[1]]) == 1, "no second greeting"
    assert (await api.post("/api/v1/campaign/create", json={}, headers=ch)).status_code != 403


async def test_welcome_email_skipped_gracefully_without_smtp(api):
    _, user, org_id = await make_client_user("PENDING")
    result = await emails.send_welcome_email(org_id, plan_name="Pro", plan_expires_at=None)
    assert result.sent is False and "SMTP" in result.error


def test_welcome_template_escapes_and_is_branded():
    subject, text, html = emails.render_welcome(plan_name="<script>x</script>", plan_expires_at=None)
    assert "<script>" not in html and "&lt;script&gt;" in html
    assert "24/7 AI Call Agent" in html and "Z Cloud Digitech" in html


# ------------------------------------------------------------- phone + WhatsApp OTP


@pytest.fixture
def wa(monkeypatch):
    monkeypatch.setattr(constants, "WHATSAPP_PHONE_NUMBER_ID", "123456")
    monkeypatch.setattr(constants, "WHATSAPP_ACCESS_TOKEN", "wa-token")
    monkeypatch.setattr(constants, "WHATSAPP_OTP_TEMPLATE_NAME", "zcv_otp")
    # Tests issue several codes back to back; the cooldown has its own test.
    monkeypatch.setattr(phone_service, "RESEND_COOLDOWN", timedelta(0))
    codes = []

    async def fake_send(phone, code):
        codes.append((phone, code))

    monkeypatch.setattr(whatsapp, "send_otp", fake_send)
    return codes


def new_phone():
    return "+9198" + str(uuid.uuid4().int)[:8]


async def link_phone(api, headers, phone, codes):
    r = await api.post("/api/v1/auth/phone/link/request-otp", json={"phone": phone}, headers=headers)
    assert r.status_code == 200, r.text
    v = await api.post("/api/v1/auth/phone/link/verify", json={"phone": phone, "code": codes[-1][1]}, headers=headers)
    assert v.status_code == 200, v.text


async def test_unconfigured_whatsapp_says_so(api):
    cfg = await api.get("/api/v1/auth/phone/config")
    assert cfg.json() == {"enabled": False}
    r = await api.post("/api/v1/auth/phone/request-otp", json={"phone": "+919876543210"})
    assert r.status_code == 503 and "not configured" in r.json()["detail"]


async def test_phone_login_flow_with_single_use_code(api, wa):
    assert (await api.get("/api/v1/auth/phone/config")).json() == {"enabled": True}
    h, user, org_id = await make_client_user("ACTIVE")
    phone = new_phone()
    await link_phone(api, h, phone, wa)

    r = await api.post("/api/v1/auth/phone/request-otp", json={"phone": phone, "purpose": "login"})
    assert r.status_code == 200
    code = wa[-1][1]
    assert wa[-1][0] == phone and len(code) == 6 and code.isdigit()
    login = await api.post("/api/v1/auth/phone/login", json={"phone": phone, "code": code})
    assert login.status_code == 200, login.text
    assert login.json()["user"]["id"] == user.id and login.json()["token"]
    me = await api.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {login.json()['token']}"})
    assert me.status_code == 200
    reuse = await api.post("/api/v1/auth/phone/login", json={"phone": phone, "code": code})
    assert reuse.status_code == 400, "a code works once"


async def test_wrong_codes_lock_out_after_five_attempts(api, wa):
    h, _, _ = await make_client_user("ACTIVE")
    phone = new_phone()
    await link_phone(api, h, phone, wa)
    await api.post("/api/v1/auth/phone/request-otp", json={"phone": phone, "purpose": "login"})
    real = wa[-1][1]
    wrong = "000000" if real != "000000" else "111111"
    for _ in range(5):
        assert (await api.post("/api/v1/auth/phone/login", json={"phone": phone, "code": wrong})).status_code == 400
    assert (await api.post("/api/v1/auth/phone/login", json={"phone": phone, "code": real})).status_code == 400


async def test_unknown_number_gets_same_answer_and_no_message(api, wa):
    r = await api.post("/api/v1/auth/phone/request-otp", json={"phone": new_phone(), "purpose": "login"})
    assert r.status_code == 200 and "registered" in r.json()["message"]
    assert wa == []


async def test_resend_cooldown_and_phone_validation(api, wa, monkeypatch):
    h, _, _ = await make_client_user("ACTIVE")
    phone = new_phone()
    await link_phone(api, h, phone, wa)
    first = await api.post("/api/v1/auth/phone/request-otp", json={"phone": phone, "purpose": "login"})
    assert first.status_code == 200
    monkeypatch.setattr(phone_service, "RESEND_COOLDOWN", timedelta(seconds=60))
    again = await api.post("/api/v1/auth/phone/request-otp", json={"phone": phone, "purpose": "login"})
    assert again.status_code == 429
    bad = await api.post("/api/v1/auth/phone/request-otp", json={"phone": "98765", "purpose": "login"})
    assert bad.status_code == 400
    assert phone_service.normalize_phone("+91 98765-43210") == "+919876543210"
    assert phone_service.normalize_phone("0091 9876543210") == "+919876543210"


async def test_password_reset_by_whatsapp_keeps_email_login_working(api, wa):
    email = f"{uniq('reset')}@example.com"
    h, user, _ = await make_client_user("ACTIVE", email=email)
    phone = new_phone()
    await link_phone(api, h, phone, wa)
    await api.post("/api/v1/auth/phone/request-otp", json={"phone": phone, "purpose": "reset"})
    code = wa[-1][1]
    short = await api.post("/api/v1/auth/phone/reset-password", json={"phone": phone, "code": code, "new_password": "short"})
    assert short.status_code == 422
    ok = await api.post("/api/v1/auth/phone/reset-password", json={"phone": phone, "code": code, "new_password": "brand-new-pass-1"})
    assert ok.status_code == 200, ok.text
    login = await api.post("/api/v1/auth/login", json={"email": email, "password": "brand-new-pass-1"})
    assert login.status_code == 200
    # A LOGIN code cannot be used for a reset and vice versa.
    await api.post("/api/v1/auth/phone/request-otp", json={"phone": phone, "purpose": "login"})
    cross = await api.post("/api/v1/auth/phone/reset-password",
                           json={"phone": phone, "code": wa[-1][1], "new_password": "another-pass-1"})
    assert cross.status_code == 400


async def test_phone_cannot_be_linked_to_two_accounts(api, wa):
    h1, _, _ = await make_client_user("ACTIVE")
    h2, _, _ = await make_client_user("ACTIVE")
    phone = new_phone()
    await link_phone(api, h1, phone, wa)
    r = await api.post("/api/v1/auth/phone/link/request-otp", json={"phone": phone}, headers=h2)
    assert r.status_code == 409


async def test_delivery_failure_is_reported_not_hidden(api, wa, monkeypatch):
    h, _, _ = await make_client_user("ACTIVE")
    phone = new_phone()
    await link_phone(api, h, phone, wa)

    async def boom(phone, code):
        raise whatsapp.WhatsAppError("down")

    monkeypatch.setattr(whatsapp, "send_otp", boom)
    r = await api.post("/api/v1/auth/phone/request-otp", json={"phone": phone, "purpose": "login"})
    assert r.status_code == 502 and "could not send" in r.json()["detail"].lower()


def test_whatsapp_payload_uses_template_and_button(monkeypatch):
    monkeypatch.setattr(constants, "WHATSAPP_OTP_TEMPLATE_NAME", "zcv_otp")
    payload = whatsapp.build_payload("+919876543210", "123456")
    assert payload["to"] == "919876543210" and payload["template"]["name"] == "zcv_otp"
    kinds = [c["type"] for c in payload["template"]["components"]]
    assert kinds == ["body", "button"]
