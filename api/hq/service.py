"""HQ business logic: platform admins, invites, tenant control, demo requests, audit.
All persistence goes through db_client.hq_* (api/db/hq_client.py)."""

from __future__ import annotations

import hashlib
import secrets
from datetime import UTC, datetime, timedelta
from typing import Any

from loguru import logger

from api import constants
from api.billing.emails import send_welcome_email
from api.db import db_client
from api.db.models import UserModel
from api.hq import mailer
from api.hq.events import publish_event
from api.hq.permissions import PARTNER_ROLES, SUPER_ADMIN
from api.utils.auth import hash_password, verify_password

ACCOUNT_STATUSES = ("ACTIVE", "SUSPENDED", "PENDING")


class HqError(Exception):
    def __init__(self, message: str, status_code: int = 400, code: str = "bad_request"):
        super().__init__(message)
        self.message = message
        self.status_code = status_code
        self.code = code


# ----------------------------------------------------------------------------
# Audit
# ----------------------------------------------------------------------------


async def audit(
    actor: UserModel | None,
    action: str,
    target_type: str | None = None,
    target_id: Any = None,
    detail: dict[str, Any] | None = None,
) -> None:
    try:
        await db_client.hq_add_audit(
            actor_user_id=getattr(actor, "id", None),
            actor_email=getattr(actor, "email", None),
            action=action,
            target_type=target_type,
            target_id=str(target_id) if target_id is not None else None,
            detail=detail or {},
        )
    except Exception:
        logger.exception("hq audit write failed for {}", action)


# ----------------------------------------------------------------------------
# Platform admins
# ----------------------------------------------------------------------------


async def get_admin_for_user(user_id: int) -> dict[str, Any] | None:
    return await db_client.hq_get_admin_by_user_id(user_id)


async def _get_or_create_user(email: str, password_hash: str | None = None) -> UserModel:
    user = await db_client.get_user_by_email(email)
    if user:
        return user
    return await db_client.create_user_with_email(email=email, password_hash=password_hash)  # type: ignore[arg-type]


async def ensure_super_admins() -> list[str]:
    """Idempotently make every HQ_SUPER_ADMIN_EMAILS address a SUPER_ADMIN. They can sign in with
    Google immediately and set a password with scripts/hq_set_password.py."""
    done: list[str] = []
    for email in constants.HQ_SUPER_ADMIN_EMAILS:
        user = await _get_or_create_user(email)
        await db_client.hq_ensure_super_admin(user.id)
        done.append(email)
    return done


async def set_user_password(email: str, password: str) -> None:
    if len(password) < 10:
        raise HqError("Password must be at least 10 characters")
    user = await db_client.get_user_by_email(email)
    if not user:
        raise HqError("No such user", 404, "not_found")
    await db_client.hq_set_user_password_hash(user.id, hash_password(password))


async def authenticate_admin_password(email: str, password: str) -> tuple[UserModel, dict[str, Any]]:
    user = await db_client.get_user_by_email(email)
    # One error for unknown user / wrong password / not an admin: no account probing.
    invalid = HqError("Invalid email or password", 401, "invalid_credentials")
    if not user or not user.password_hash or not verify_password(password, user.password_hash):
        raise invalid
    admin = await get_admin_for_user(user.id)
    if not admin:
        raise invalid
    return user, admin


async def list_admins() -> list[dict[str, Any]]:
    return await db_client.hq_list_admins()


async def update_admin(actor: UserModel, admin_id: int, *, role: str | None, status: str | None) -> dict[str, Any]:
    if role is not None and role not in PARTNER_ROLES:
        raise HqError("Invalid role")
    if status is not None and status not in ("ACTIVE", "DISABLED"):
        raise HqError("Invalid status")
    result = await db_client.hq_update_admin(admin_id, role=role, status=status)
    if result is None:
        raise HqError("Admin not found", 404, "not_found")
    if result.get("super_admin"):
        raise HqError("Super Admin accounts are managed through HQ_SUPER_ADMIN_EMAILS", 403, "forbidden")
    await audit(actor, "partner.updated", "platform_admin", admin_id, {"role": result["role"], "status": result["status"]})
    return {"id": result["id"], "role": result["role"], "status": result["status"]}


# ----------------------------------------------------------------------------
# Invites (partner admins and manually onboarded client owners)
# ----------------------------------------------------------------------------


def _hash_token(raw: str) -> str:
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def invite_url(raw_token: str) -> str:
    return f"{constants.UI_APP_URL.rstrip('/')}/hq-admin/accept-invite/{raw_token}"


async def create_invite(
    actor: UserModel, *, kind: str, email: str, role: str | None = None, organization_id: int | None = None
) -> tuple[dict[str, Any], str]:
    """Create a single-use invite and try to e-mail it. Returns (public info, raw link)."""
    email = email.strip().lower()
    if "@" not in email:
        raise HqError("A valid e-mail address is required")
    if kind == "PARTNER_ADMIN" and role not in PARTNER_ROLES:
        raise HqError(f"role must be one of {', '.join(PARTNER_ROLES)}")
    raw = secrets.token_urlsafe(32)
    expires = datetime.now(UTC) + timedelta(days=constants.HQ_INVITE_TTL_DAYS)
    invite_id = await db_client.hq_create_invite(
        kind=kind, email=email, role=role, organization_id=organization_id,
        token_hash=_hash_token(raw), expires_at=expires, invited_by_user_id=actor.id,
    )
    link = invite_url(raw)
    if kind == "PARTNER_ADMIN":
        subject = "You have been invited to the Z Cloud Voice partner portal"
        what = f"a Z Cloud Voice HQ partner admin ({role})"
    else:
        subject = "Your Z Cloud Voice account is ready"
        what = "the owner of your Z Cloud Voice account"
    text_body = (
        f"Hello,\n\nZ Cloud Digitech has invited you to be {what}.\n\n"
        f"Activate it here (valid {constants.HQ_INVITE_TTL_DAYS} days, single use):\n{link}\n\n"
        f"Questions? Reply to {constants.SUPPORT_EMAIL}.\n\nZ Cloud Digitech"
    )
    result = await mailer.send_email(email, subject, text_body)
    await db_client.hq_set_invite_email_result(invite_id, result.sent, result.error)
    await audit(actor, f"invite.created.{kind.lower()}", "invite", invite_id, {"email": email, "role": role, "email_sent": result.sent})
    return (
        {
            "id": invite_id, "kind": kind, "email": email, "role": role, "organization_id": organization_id,
            "expires_at": expires, "email_sent": result.sent, "email_error": result.error,
        },
        link,
    )


async def _load_invite(raw_token: str) -> dict[str, Any]:
    invite = await db_client.hq_get_invite_by_hash(_hash_token(raw_token))
    if (
        invite is None
        or invite["revoked_at"] is not None
        or invite["accepted_at"] is not None
        or invite["expires_at"] < datetime.now(UTC)
    ):
        raise HqError("This invitation is invalid, expired or already used", 404, "invite_invalid")
    return invite


async def describe_invite(raw_token: str) -> dict[str, Any]:
    invite = await _load_invite(raw_token)
    return {"kind": invite["kind"], "email": invite["email"], "role": invite["role"], "expires_at": invite["expires_at"]}


async def accept_invite(raw_token: str, *, password: str | None, name: str | None = None) -> UserModel:
    """Activate an invite with a password (Google activation: accept_invite_for_verified_email)."""
    if not password or len(password) < 10:
        raise HqError("Password must be at least 10 characters")
    invite = await _load_invite(raw_token)
    user = await db_client.get_user_by_email(invite["email"])
    if user is None:
        user = await db_client.create_user_with_email(
            email=invite["email"], password_hash=hash_password(password), name=name
        )
    elif user.password_hash:
        # Existing account: it must prove ownership; an invite alone never resets a password.
        if not verify_password(password, user.password_hash):
            raise HqError("Use your existing password to accept this invitation", 403, "existing_account")
    else:
        await db_client.hq_set_user_password_hash(user.id, hash_password(password))
    await _apply_invite(invite, user)
    return user


async def accept_invite_for_verified_email(raw_token: str, verified_email: str) -> UserModel:
    """Google path: the verified Google address must equal the invited address."""
    invite = await _load_invite(raw_token)
    if invite["email"].lower() != verified_email.strip().lower():
        raise HqError("This invitation was sent to a different e-mail address", 403, "invite_email_mismatch")
    user = await _get_or_create_user(invite["email"])
    await _apply_invite(invite, user)
    return user


async def _apply_invite(invite: dict[str, Any], user: UserModel) -> None:
    if invite["kind"] == "PARTNER_ADMIN":
        await db_client.hq_upsert_partner_admin(user.id, invite["role"], invite["invited_by_user_id"])
    elif invite["kind"] == "CLIENT_OWNER" and invite["organization_id"]:
        await db_client.add_user_to_organization(user.id, invite["organization_id"])
        await db_client.update_user_selected_organization(user.id, invite["organization_id"])
    await db_client.hq_mark_invite_accepted(invite["id"])
    await audit(user, f"invite.accepted.{invite['kind'].lower()}", "invite", invite["id"], {"email": user.email, "role": invite["role"]})


async def list_invites() -> list[dict[str, Any]]:
    now = datetime.now(UTC)
    out = []
    for i in await db_client.hq_list_invites():
        status = "ACCEPTED" if i["accepted_at"] else "REVOKED" if i["revoked_at"] else "EXPIRED" if i["expires_at"] < now else "PENDING"
        out.append(
            {
                "id": i["id"], "kind": i["kind"], "email": i["email"], "role": i["role"],
                "organization_id": i["organization_id"], "status": status, "expires_at": i["expires_at"],
                "email_sent": i["email_sent_at"] is not None, "email_error": i["email_error"],
                "created_at": i["created_at"],
            }
        )
    return out


async def revoke_invite(actor: UserModel, invite_id: int) -> None:
    if not await db_client.hq_revoke_invite(invite_id):
        raise HqError("Invite not found or already accepted", 404, "not_found")
    await audit(actor, "invite.revoked", "invite", invite_id)


# ----------------------------------------------------------------------------
# Tenant (organization) control
# ----------------------------------------------------------------------------


async def list_organizations(*, q: str | None, status: str | None, limit: int, offset: int) -> list[dict[str, Any]]:
    return await db_client.hq_list_organizations(
        q=f"%{q.strip()}%" if q and q.strip() else None,
        status=status if status in ACCOUNT_STATUSES else None,
        limit=min(max(limit, 1), 200),
        offset=max(offset, 0),
    )


async def get_organization(org_id: int) -> dict[str, Any]:
    rows = await db_client.hq_list_organizations(q=None, status=None, limit=1, offset=0, org_id=org_id)
    if not rows:
        raise HqError("Organization not found", 404, "not_found")
    org = rows[0]
    org["members"] = await db_client.hq_get_org_members(org_id)
    return org


async def list_calls(*, org_id: int | None, limit: int, offset: int) -> list[dict[str, Any]]:
    return await db_client.hq_list_calls(org_id=org_id, limit=min(max(limit, 1), 200), offset=max(offset, 0))


async def platform_summary() -> dict[str, Any]:
    return await db_client.hq_platform_summary()


async def _update_org(org_id: int, **values: Any) -> dict[str, Any]:
    result = await db_client.hq_update_organization(org_id, **values)
    if result is None:
        raise HqError("Organization not found", 404, "not_found")
    return result


async def suspend_organization(actor: UserModel, org_id: int, reason: str) -> dict[str, Any]:
    reason = (reason or "").strip()[:500]
    if not reason:
        raise HqError("A suspension reason is required")
    org = await _update_org(org_id, account_status="SUSPENDED", suspended_reason=reason, suspended_at=datetime.now(UTC))
    await audit(actor, "organization.suspended", "organization", org_id, {"reason": reason})
    return {"id": org["id"], "account_status": org["account_status"]}


async def activate_organization(actor: UserModel, org_id: int) -> dict[str, Any]:
    previous = await db_client.hq_get_org_account_status(org_id)
    org = await _update_org(org_id, account_status="ACTIVE", suspended_reason=None, suspended_at=None)
    await audit(actor, "organization.activated", "organization", org_id)
    await publish_event(
        "billing.activated", org_id,
        {"plan_name": org["plan_name"], "plan_expires_at": org["plan_expires_at"].isoformat() if org["plan_expires_at"] else None,
         "source": "hq"},
    )
    await _ledger_admin(org_id, actor, org["plan_name"], org["plan_expires_at"], "hq_activation")
    if previous == "PENDING":  # first activation of a self-signed-up client: greet them
        await send_welcome_email(org_id, plan_name=org["plan_name"], plan_expires_at=org["plan_expires_at"])
    return {"id": org["id"], "account_status": org["account_status"]}


async def _ledger_admin(org_id: int, actor: UserModel, plan_name: str | None, expires: datetime | None, source: str) -> None:
    """Billing_Ledger row for a manual (non-Razorpay) activation. Never raises."""
    from api.services import gsheets

    await gsheets.record_billing_for_org(
        org_id, plan=plan_name, amount_minor=None, currency=None, payment_id=f"admin:{actor.id}",
        source=source, expiry=expires,
    )


async def assign_plan(
    actor: UserModel, org_id: int, *, plan_name: str, monthly_minutes_quota: int | None, plan_expires_at: datetime | None
) -> dict[str, Any]:
    plan_name = (plan_name or "").strip()[:64]
    if not plan_name:
        raise HqError("plan_name is required")
    if monthly_minutes_quota is not None and monthly_minutes_quota < 0:
        raise HqError("monthly_minutes_quota cannot be negative")
    org = await _update_org(
        org_id, plan_name=plan_name, monthly_minutes_quota=monthly_minutes_quota, plan_expires_at=plan_expires_at
    )
    detail = {
        "plan_name": plan_name, "monthly_minutes_quota": monthly_minutes_quota,
        "plan_expires_at": plan_expires_at.isoformat() if plan_expires_at else None,
    }
    await audit(actor, "organization.plan_assigned", "organization", org_id, detail)
    await publish_event("billing.activated", org_id, detail)
    await _ledger_admin(org_id, actor, org["plan_name"], org["plan_expires_at"], "hq_plan_assigned")
    return {"id": org["id"], "plan_name": org["plan_name"], "monthly_minutes_quota": org["monthly_minutes_quota"],
            "plan_expires_at": org["plan_expires_at"]}


async def onboard_organization(
    actor: UserModel, *, business_name: str, owner_email: str, plan_name: str | None,
    monthly_minutes_quota: int | None, plan_expires_at: datetime | None,
) -> dict[str, Any]:
    """Create an ACTIVE organization whose owner has no password yet, plus an activation link
    (e-mailed when SMTP is configured, otherwise returned to the admin)."""
    owner_email = owner_email.strip().lower()
    business_name = (business_name or "").strip()
    if len(business_name) < 2:
        raise HqError("business_name is required")
    if "@" not in owner_email:
        raise HqError("A valid owner_email is required")
    if await db_client.get_user_by_email(owner_email):
        raise HqError("A user with this e-mail already exists", 409, "email_exists")

    user = await db_client.create_user_with_email(email=owner_email, password_hash=None, name=business_name)  # type: ignore[arg-type]
    organization, _ = await db_client.get_or_create_organization_by_provider_id(
        org_provider_id=f"org_{user.provider_id}", user_id=user.id
    )
    await db_client.add_user_to_organization(user.id, organization.id)
    await db_client.update_user_selected_organization(user.id, organization.id)
    await _update_org(
        organization.id, account_status="ACTIVE", plan_name=(plan_name or "").strip()[:64] or None,
        monthly_minutes_quota=monthly_minutes_quota, plan_expires_at=plan_expires_at, onboarded_by_user_id=actor.id,
    )
    invite, link = await create_invite(actor, kind="CLIENT_OWNER", email=owner_email, organization_id=organization.id)
    await audit(actor, "organization.onboarded", "organization", organization.id, {"business_name": business_name, "owner_email": owner_email})
    await publish_event(
        "tenant.onboarded", organization.id,
        {"business_name": business_name, "owner_email": owner_email, "plan_name": plan_name, "source": "hq"},
    )
    await publish_event(
        "billing.activated", organization.id,
        {"plan_name": plan_name, "plan_expires_at": plan_expires_at.isoformat() if plan_expires_at else None, "source": "hq_onboarding"},
    )
    await _ledger_admin(organization.id, actor, plan_name, plan_expires_at, "hq_onboarding")
    welcome = await send_welcome_email(
        organization.id, plan_name=plan_name, plan_expires_at=plan_expires_at, to=owner_email
    )
    return {
        "organization_id": organization.id, "owner_email": owner_email, "invite": invite,
        "activation_url": None if invite["email_sent"] else link,
        "welcome_email_sent": welcome.sent,
    }


# ----------------------------------------------------------------------------
# Demo requests
# ----------------------------------------------------------------------------


async def create_demo_request(
    *, name: str, email: str, company: str | None, phone: str | None, message: str | None, country: str | None
) -> int:
    name, email = (name or "").strip(), (email or "").strip().lower()
    if len(name) < 2 or "@" not in email:
        raise HqError("Name and a valid e-mail are required")
    req_id = await db_client.hq_create_demo_request(
        name=name[:200], email=email[:320], company=(company or "")[:200] or None,
        phone=(phone or "")[:50] or None, message=(message or "")[:2000] or None,
        country=(country or "")[:2].upper() or None,
    )
    if req_id is None:
        raise HqError("We already received your request. We will contact you shortly.", 429, "duplicate")
    await publish_event(
        "demo.requested", None,
        {"demo_request_id": req_id, "name": name, "email": email, "company": company, "country": country},
    )
    return req_id


async def list_demo_requests(status: str | None, limit: int, offset: int) -> list[dict[str, Any]]:
    return await db_client.hq_list_demo_requests(status, min(max(limit, 1), 200), max(offset, 0))


async def update_demo_request(actor: UserModel, request_id: int, status: str) -> dict[str, Any]:
    if status not in ("NEW", "CONTACTED", "CONVERTED", "REJECTED"):
        raise HqError("Invalid status")
    if not await db_client.hq_update_demo_request(request_id, status, actor.id):
        raise HqError("Demo request not found", 404, "not_found")
    await audit(actor, "demo_request.updated", "demo_request", request_id, {"status": status})
    return {"id": request_id, "status": status}


async def list_audit(limit: int, offset: int) -> list[dict[str, Any]]:
    return await db_client.hq_list_audit(min(max(limit, 1), 200), max(offset, 0))


# ----------------------------------------------------------------------------
# Billing plans (configured here; there is no public pricing page)
# ----------------------------------------------------------------------------


def _plan_error(exc: Exception) -> HqError:
    return HqError(getattr(exc, "message", str(exc)))


async def list_plans() -> list[dict[str, Any]]:
    return await db_client.billing_list_plans(active_only=False)


async def create_plan(actor: UserModel, **fields: Any) -> dict[str, Any]:
    from api.billing.service import BillingError, clean_plan_fields

    try:
        clean = clean_plan_fields(**fields)
    except BillingError as e:
        raise _plan_error(e)
    plan = await db_client.billing_create_plan(**clean, is_active=True)
    await audit(actor, "plan.created", "plan", plan["id"], {"name": plan["name"], "amount_minor": plan["amount_minor"]})
    return plan


async def update_plan(actor: UserModel, plan_id: int, *, is_active: bool | None, **fields: Any) -> dict[str, Any]:
    from api.billing.service import BillingError, clean_plan_fields

    try:
        clean = clean_plan_fields(**fields)
    except BillingError as e:
        raise _plan_error(e)
    if is_active is not None:
        clean["is_active"] = is_active
    plan = await db_client.billing_update_plan(plan_id, **clean)
    if plan is None:
        raise HqError("Plan not found", 404, "not_found")
    await audit(actor, "plan.updated", "plan", plan_id, {"name": plan["name"], "is_active": plan["is_active"]})
    return plan


async def assign_billing_plan(actor: UserModel, org_id: int, plan_id: int | None) -> dict[str, Any]:
    """Choose the plan a client will pay for (None clears it: they may then pick any active plan)."""
    if plan_id is not None:
        plan = await db_client.billing_get_plan(plan_id)
        if plan is None or not plan["is_active"]:
            raise HqError("Plan not found", 404, "not_found")
    if not await db_client.billing_set_assigned_plan(org_id, plan_id):
        raise HqError("Organization not found", 404, "not_found")
    await audit(actor, "organization.billing_plan_assigned", "organization", org_id, {"plan_id": plan_id})
    return {"organization_id": org_id, "assigned_plan_id": plan_id}
