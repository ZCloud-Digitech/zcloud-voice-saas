"""Branded welcome / greeting e-mail sent when an account is activated or onboarded."""

from __future__ import annotations

from datetime import datetime
from html import escape

from loguru import logger

from api import constants
from api.db import db_client
from api.hq import mailer


def render_welcome(
    *, plan_name: str | None, plan_expires_at: datetime | None, api_key: str | None = None
) -> tuple[str, str, str]:
    """Returns (subject, plain text, html). Every dynamic value is HTML-escaped."""
    login_url = f"{constants.UI_APP_URL.rstrip('/')}/auth/login"
    plan = plan_name or "your plan"
    until = plan_expires_at.strftime("%d %b %Y") if plan_expires_at else None
    support = constants.SUPPORT_EMAIL
    subject = "Welcome to Z Cloud Voice – your 24/7 AI Call Agent is ready"

    text = (
        "Welcome to Z Cloud Voice!\n\n"
        f"Your account is active on {plan}"
        + (f" (valid until {until})" if until else "")
        + ".\nYou can now create voice agents, launch campaigns and take live calls.\n\n"
        + (
            f"Your Z Cloud API key (shown once, keep it safe):\n{api_key}\n"
            "Paste it in Agent Studio > Model to activate managed voice.\n\n"
            if api_key
            else ""
        )
        + f"Sign in: {login_url}\n\nNeed a hand? Write to {support}.\n\n"
        "Z Cloud Digitech"
    )
    key_block = (
        '<div style="margin:0 0 16px;padding:14px 16px;background:#f1f5f9;border-radius:8px;">'
        '<div style="font-size:12px;color:#475569;margin-bottom:6px;">Your Z Cloud API key (shown once)</div>'
        f'<code style="font-size:14px;word-break:break-all;">{escape(api_key)}</code>'
        '<div style="font-size:12px;color:#475569;margin-top:6px;">Paste it in Agent Studio &rsaquo; Model.</div></div>'
        if api_key
        else ""
    )
    plan_line = f"<strong>{escape(plan)}</strong>" + (f" &middot; valid until {escape(until)}" if until else "")
    html = f"""<!doctype html>
<html><body style="margin:0;background:#f4f5f7;font-family:Segoe UI,Arial,sans-serif;color:#1f2937;">
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="padding:24px 0;"><tr><td align="center">
<table role="presentation" width="600" cellpadding="0" cellspacing="0" style="max-width:600px;background:#ffffff;border-radius:12px;overflow:hidden;">
<tr><td style="background:#0f172a;padding:24px 32px;color:#ffffff;">
<div style="font-size:20px;font-weight:700;">Z Cloud Voice</div>
<div style="font-size:13px;opacity:.8;">24/7 AI Call Agent &middot; by Z Cloud Digitech</div></td></tr>
<tr><td style="padding:32px;">
<h1 style="margin:0 0 12px;font-size:22px;">Welcome aboard!</h1>
<p style="margin:0 0 16px;line-height:1.6;">Your account is now active on {plan_line}.
You can create voice agents, launch campaigns and take live calls right away.</p>
{key_block}
<p style="margin:24px 0;"><a href="{escape(login_url, quote=True)}" style="background:#2563eb;color:#ffffff;text-decoration:none;padding:12px 22px;border-radius:8px;font-weight:600;display:inline-block;">Open your dashboard</a></p>
<p style="margin:0;line-height:1.6;color:#4b5563;">Need a hand? Reply to this e-mail or write to
<a href="mailto:{escape(support, quote=True)}">{escape(support)}</a>.</p></td></tr>
<tr><td style="padding:16px 32px;background:#f9fafb;font-size:12px;color:#6b7280;">Z Cloud Digitech</td></tr>
</table></td></tr></table></body></html>"""
    return subject, text, html


async def send_welcome_email(
    organization_id: int, *, plan_name: str | None, plan_expires_at: datetime | None, to: str | None = None,
    api_key: str | None = None,
) -> mailer.MailResult:
    """Never raises. Skipped (and reported as not sent) when SMTP is unconfigured."""
    try:
        recipient = to or await db_client.billing_org_owner_email(organization_id)
        if not recipient:
            return mailer.MailResult(sent=False, error="No recipient e-mail for this organization")
        from api.billing.zcloud_key import issue_for_org

        try:
            api_key = api_key or await issue_for_org(organization_id)
        except Exception:
            logger.exception("Z Cloud key issuance failed for org {}", organization_id)
        subject, text, html = render_welcome(plan_name=plan_name, plan_expires_at=plan_expires_at, api_key=api_key)
        result = await mailer.send_email(recipient, subject, text, html)
        if not result.sent:
            logger.info("Welcome e-mail not sent for org {}: {}", organization_id, result.error)
        return result
    except Exception as exc:  # a greeting must never break activation
        logger.exception("Welcome e-mail failed for org {}", organization_id)
        return mailer.MailResult(sent=False, error=f"{type(exc).__name__}: {exc}"[:400])
