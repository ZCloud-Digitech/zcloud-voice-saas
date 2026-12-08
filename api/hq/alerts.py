"""Email + WhatsApp notifications for quota, expiry and AI-fallback alerts. Never raises."""

from __future__ import annotations

from loguru import logger

from api import constants
from api.auth_phone import whatsapp
from api.db import db_client
from api.hq import mailer


async def _whatsapp(phone: str | None, text: str) -> None:
    if not phone:
        return
    try:
        await whatsapp.send_alert(phone, text)
    except Exception as exc:  # noqa: BLE001
        logger.warning("WhatsApp alert to {} failed: {}", phone[:4] + "…", exc)


async def _email(to: str | None, subject: str, text: str) -> None:
    if not to:
        return
    res = await mailer.send_email(to, subject, text)
    if not res.sent:
        logger.warning("alert e-mail to {} not sent: {}", to, res.error)


async def notify_admin(subject: str, text: str) -> None:
    await _email(constants.ALERT_EMAIL_TO, subject, text)
    await _whatsapp(constants.ALERT_WHATSAPP_TO, f"{subject}\n{text}")


async def notify_client(org_id: int, subject: str, text: str) -> None:
    if not constants.ALERT_NOTIFY_CLIENT:
        return
    try:
        await _email(await db_client.billing_org_owner_email(org_id), subject, text)
        await _whatsapp(await db_client.billing_org_owner_phone(org_id), f"{subject}\n{text}")
    except Exception:  # noqa: BLE001
        logger.exception("client alert failed for org {}", org_id)


async def _label(org_id: int) -> str:
    return (await db_client.billing_org_label(org_id)) or f"org {org_id}"


async def quota_low(org_id: int, *, used: float, quota: int, percent_left: int) -> None:
    label = await _label(org_id)
    subject = f"Z Cloud Voice: low quota ({percent_left}% left) - {label}"
    body = (
        f"{label} has used {used:.0f} of {quota} minutes this month; only {percent_left}% remains.\n"
        f"Top up or upgrade the plan before calls are blocked. Support: {constants.SUPPORT_EMAIL}"
    )
    await notify_admin(subject, body)
    await notify_client(org_id, "Your Z Cloud Voice minutes are running low", body)


async def expiry_reminder(org_id: int, *, plan: str | None, expires_iso: str, days_left: int) -> None:
    label = await _label(org_id)
    when = "tomorrow" if days_left <= 1 else f"in {days_left} days"
    body = (
        f"The {plan or 'current'} plan for {label} expires {when} ({expires_iso[:10]}). "
        f"Renew from the Billing page to avoid service interruption. Support: {constants.SUPPORT_EMAIL}"
    )
    await notify_admin(f"Z Cloud Voice: plan expiring {when} - {label}", body)
    await notify_client(org_id, f"Your Z Cloud Voice plan expires {when}", body)


async def plan_locked(org_id: int, *, plan: str | None, expires_iso: str) -> None:
    label = await _label(org_id)
    body = (
        f"The {plan or 'current'} plan for {label} expired on {expires_iso[:10]} and the "
        f"{constants.BILLING_GRACE_HOURS}h grace period has ended. Agents and calls are locked "
        f"(billing_required) until the plan is renewed on the Billing page."
    )
    await notify_admin(f"Z Cloud Voice: account locked - {label}", body)
    await notify_client(org_id, "Your Z Cloud Voice plan has expired", body)


async def ai_fallback(kind: str, failed: str, active: str, org_id: int | None = None) -> None:
    await notify_admin(
        f"Z Cloud Voice: {kind} provider failover",
        f"{kind} provider '{failed}' failed; the live call continued on '{active}'. Check provider status.",
    )
