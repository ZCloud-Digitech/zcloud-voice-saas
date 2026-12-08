"""Billing rules: plan validation, Razorpay order creation, payment settlement, billing gate."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from fastapi import HTTPException
from loguru import logger

from api import constants
from api.billing import razorpay
from api.billing.emails import send_welcome_email
from api.db import db_client
from api.db.models import UserModel
from api.hq.events import publish_event
from api.services import gsheets

CURRENCIES = ("INR", "USD")
MAX_AMOUNT_MINOR = 100_000_000  # 10,00,000.00 in the smallest unit; sanity cap against typos


class BillingError(Exception):
    def __init__(self, message: str, status_code: int = 400):
        super().__init__(message)
        self.message = message
        self.status_code = status_code


# ------------------------------------------------------------------ billing gate


async def ensure_org_billing_active(organization_id: int | None) -> None:
    """Block creating agents / launching campaigns / live calls until the account is ACTIVE.

    PENDING (self-signed-up, unpaid) and SUSPENDED accounts can still read their profile and
    billing screen; everything that creates or runs voice agents calls this first."""
    if organization_id is None:
        return
    try:
        status = await db_client.hq_get_org_account_status(organization_id)
    except Exception:
        # Same stance as quota_service: an unreadable status must not take the whole API down.
        logger.exception("Could not read organization account status for the billing gate")
        return
    if status in (None, "ACTIVE"):
        return
    if status == "PENDING":
        raise HTTPException(
            status_code=403,
            detail="Payment required: pay for a plan on the Billing page or ask Z Cloud Digitech to activate your account.",
            headers={"X-ZCloud-Error": "billing_required"},
        )
    raise HTTPException(
        status_code=403,
        detail="This account is suspended. Please contact Z Cloud Digitech support.",
        headers={"X-ZCloud-Error": "account_suspended"},
    )


# ------------------------------------------------------------------------ plans


def clean_plan_fields(
    *, name: str, description: str | None, amount_minor: int, currency: str, validity_days: int,
    monthly_minutes_quota: int | None, sort_order: int,
) -> dict[str, Any]:
    name = (name or "").strip()[:64]
    if len(name) < 2:
        raise BillingError("Plan name is required")
    currency = (currency or "").upper()
    if currency not in CURRENCIES:
        raise BillingError(f"currency must be one of {', '.join(CURRENCIES)}")
    if not 100 <= amount_minor <= MAX_AMOUNT_MINOR:
        raise BillingError("amount is outside the allowed range")
    if not 1 <= validity_days <= 3650:
        raise BillingError("validity_days must be between 1 and 3650")
    if monthly_minutes_quota is not None and monthly_minutes_quota < 0:
        raise BillingError("monthly_minutes_quota cannot be negative")
    return {
        "name": name, "description": (description or "").strip()[:500] or None, "amount_minor": amount_minor,
        "currency": currency, "validity_days": validity_days, "monthly_minutes_quota": monthly_minutes_quota,
        "sort_order": sort_order,
    }


async def billing_overview(organization_id: int) -> dict[str, Any]:
    org = await db_client.billing_get_org(organization_id)
    if org is None:
        raise BillingError("Organization not found", 404)
    plans = await db_client.billing_list_plans(active_only=True)
    if org["assigned_plan_id"]:
        # An admin chose the plan for this client: that is the only one they can pay for.
        plans = [p for p in plans if p["id"] == org["assigned_plan_id"]]
    return {
        "account_status": org["account_status"],
        "payment_required": org["account_status"] == "PENDING",
        "plan_name": org["plan_name"],
        "plan_expires_at": org["plan_expires_at"],
        "assigned_plan_id": org["assigned_plan_id"],
        "plans": plans,
        "online_payment_enabled": razorpay.is_configured(),
        "support_email": constants.SUPPORT_EMAIL,
    }


# ----------------------------------------------------------------------- orders


async def create_checkout_order(user: UserModel, plan_id: int) -> dict[str, Any]:
    org_id = user.selected_organization_id
    if org_id is None:
        raise BillingError("No organization selected", 400)
    if not razorpay.is_configured():
        raise BillingError("Online payment is not configured on this server. Please contact support.", 503)
    org = await db_client.billing_get_org(org_id)
    if org is None:
        raise BillingError("Organization not found", 404)
    if org["account_status"] == "SUSPENDED":
        raise BillingError("This account is suspended. Please contact Z Cloud Digitech support.", 403)
    plan = await db_client.billing_get_plan(plan_id)
    if plan is None or not plan["is_active"]:
        raise BillingError("Plan not found", 404)
    if org["assigned_plan_id"] and org["assigned_plan_id"] != plan_id:
        raise BillingError("This plan is not available for your account", 403)
    try:
        # Amount and currency always come from our database, never from the browser.
        rp = await razorpay.create_order(
            amount_minor=plan["amount_minor"], currency=plan["currency"],
            notes={"organization_id": str(org_id), "plan_id": str(plan_id)},
        )
    except razorpay.RazorpayError as exc:
        raise BillingError(exc.message, exc.status_code) from exc
    await db_client.billing_create_order(
        organization_id=org_id, plan_id=plan_id, user_id=user.id, razorpay_order_id=rp["id"],
        amount_minor=plan["amount_minor"], currency=plan["currency"],
    )
    return {
        "order_id": rp["id"], "amount": plan["amount_minor"], "currency": plan["currency"],
        "key_id": constants.RAZORPAY_KEY_ID, "plan_name": plan["name"],
    }


async def settle_payment(
    razorpay_order_id: str, razorpay_payment_id: str, *, amount_minor: int | None
) -> dict[str, Any] | None:
    """Idempotent. Grants the plan once, then publishes billing.activated and greets the owner."""
    settled = await db_client.billing_settle_order(
        razorpay_order_id, razorpay_payment_id, amount_minor=amount_minor
    )
    if settled is None:
        return None
    expires: datetime | None = settled["plan_expires_at"]
    await publish_event(
        "billing.activated", settled["organization_id"],
        {
            "plan_name": settled["plan_name"], "plan_expires_at": expires.isoformat() if expires else None,
            "source": "razorpay", "amount_minor": settled["amount_minor"], "currency": settled["currency"],
            "razorpay_payment_id": razorpay_payment_id,
        },
    )
    await gsheets.record_billing_for_org(
        settled["organization_id"], plan=settled["plan_name"], amount_minor=settled["amount_minor"],
        currency=settled["currency"], payment_id=razorpay_payment_id, source="razorpay", expiry=expires,
    )
    if settled["previous_status"] == "PENDING":
        await send_welcome_email(settled["organization_id"], plan_name=settled["plan_name"], plan_expires_at=expires)
    logger.info("Razorpay payment settled for org {}", settled["organization_id"])
    return settled
