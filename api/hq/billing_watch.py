"""Periodic billing checks: quota-low alerts, 7/3/1-day expiry reminders, grace-period lock.

Each condition fires once (deduplicated through platform_events), publishes its event and
sends Email + WhatsApp notifications (see ``api.hq.alerts``).
"""

from __future__ import annotations

import math
from datetime import UTC, datetime, timedelta

from loguru import logger

from api import constants
from api.db import db_client
from api.hq import alerts
from api.hq.events import publish_event

EXPIRY_REMINDER_DAYS = (7, 3, 1)
EXPIRY_WARNING_DAYS = max(EXPIRY_REMINDER_DAYS)


def reminder_milestone(days_left: float) -> int | None:
    """Smallest reminder day (1/3/7) that the remaining time has reached; None if still earlier."""
    due = [m for m in EXPIRY_REMINDER_DAYS if math.ceil(days_left) <= m]
    return min(due) if due else None


async def emit_billing_expiring(now: datetime | None = None) -> int:
    """billing.expiring + reminders at 7, 3 and 1 day before expiry (once per expiry date and milestone)."""
    now = now or datetime.now(UTC)
    sent = 0
    for org in await db_client.hq_orgs_plan_expiring(now, EXPIRY_WARNING_DAYS):
        expires = org["plan_expires_at"]
        days_left = (expires - now).total_seconds() / 86400
        milestone = reminder_milestone(days_left)
        if milestone is None:
            continue
        key = f"{expires.isoformat()}|{milestone}"
        if await db_client.hq_event_exists("billing.expiring", org["org_id"], "reminder_key", key):
            continue
        await publish_event(
            "billing.expiring",
            org["org_id"],
            {"plan_name": org["plan_name"], "plan_expires_at": expires.isoformat(), "days_left": math.ceil(days_left),
             "milestone_days": milestone, "reminder_key": key},
        )
        await alerts.expiry_reminder(
            org["org_id"], plan=org["plan_name"], expires_iso=expires.isoformat(), days_left=math.ceil(days_left)
        )
        sent += 1
    return sent


async def emit_quota_low(now: datetime | None = None) -> int:
    """api.quota_low when under 15% of the month's minutes remain (once per org per month)."""
    now = now or datetime.now(UTC)
    month = now.strftime("%Y-%m")
    sent = 0
    for row in await db_client.hq_orgs_quota_usage():
        used, quota = float(row["used"] or 0), int(row["quota"])
        remaining = quota - used
        if remaining >= quota * constants.QUOTA_LOW_REMAINING_RATIO:
            continue
        if await db_client.hq_event_exists("api.quota_low", row["org_id"], "month", month):
            continue
        percent_left = max(0, round(100 * remaining / quota))
        await publish_event(
            "api.quota_low",
            row["org_id"],
            {"month": month, "used_minutes": used, "quota_minutes": quota,
             "percent_used": round(100 * used / quota), "percent_remaining": percent_left},
        )
        await alerts.quota_low(row["org_id"], used=used, quota=quota, percent_left=percent_left)
        sent += 1
    return sent


async def lock_expired_plans(now: datetime | None = None) -> int:
    """Lock ACTIVE orgs whose plan expired more than the grace period ago.

    They return to PENDING, which the billing gate reports as ``billing_required`` until a payment
    or admin activation renews the plan."""
    now = now or datetime.now(UTC)
    locked = 0
    cutoff = now - timedelta(hours=constants.BILLING_GRACE_HOURS)
    for org in await db_client.hq_orgs_plan_expired(cutoff):
        await db_client.hq_update_organization(org["org_id"], account_status="PENDING")
        expires = org["plan_expires_at"].isoformat()
        await publish_event(
            "billing.expired", org["org_id"], {"plan_name": org["plan_name"], "plan_expires_at": expires}
        )
        await alerts.plan_locked(org["org_id"], plan=org["plan_name"], expires_iso=expires)
        logger.info("locked org {} after plan expiry + grace", org["org_id"])
        locked += 1
    return locked
