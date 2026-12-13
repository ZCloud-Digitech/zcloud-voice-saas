"""Branded HTML Sign-In Security Alert emails sent non-blockingly via SMTP."""

from __future__ import annotations

import asyncio
import html as html_lib
from datetime import UTC, datetime

from loguru import logger

from api import constants
from api.hq import mailer

METHOD_LABELS = {
    "google.com": "Google OAuth",
    "google": "Google OAuth",
    "phone": "Phone SMS OTP",
    "whatsapp": "WhatsApp OTP",
    "otp": "One-Time Passcode (OTP)",
}


def build_signin_alert_email(
    *,
    recipient_email: str,
    method: str,
    portal: str = "customer",
    ip_address: str | None = None,
    user_agent: str | None = None,
    when: datetime | None = None,
) -> tuple[str, str, str]:
    """Return ``(subject, text_body, html_body)`` for a Sign-In Security Alert."""
    ts = (when or datetime.now(UTC)).strftime("%Y-%m-%d %H:%M:%S UTC")
    method_label = METHOD_LABELS.get(method.lower(), method)
    portal_label = "HQ Super Admin Portal" if portal == "hq" else "Z Cloud Voice Workspace"
    support = constants.SUPPORT_EMAIL or "zclouddigitech@gmail.com"

    subject = f"Z Cloud Voice Security Alert: New {method_label} sign-in"

    text_lines = [
        f"Hello,",
        "",
        f"A new sign-in to your {portal_label} account ({recipient_email}) was detected.",
        "",
        f"Method: {method_label}",
        f"Time:   {ts}",
    ]
    if ip_address:
        text_lines.append(f"IP:     {ip_address}")
    if user_agent:
        text_lines.append(f"Device: {user_agent[:140]}")
    text_lines.extend([
        "",
        f"If this was you, no action is needed.",
        f"If you did not authorize this sign-in, please contact {support} immediately.",
        "",
        "— Z Cloud Digitech Security Team",
    ])
    text_body = "\n".join(text_lines)

    esc_email = html_lib.escape(recipient_email)
    esc_method = html_lib.escape(method_label)
    esc_portal = html_lib.escape(portal_label)
    esc_ts = html_lib.escape(ts)
    esc_support = html_lib.escape(support)
    ip_row = (
        f'<tr><td style="padding:6px 0;color:#64748b;font-size:13px;">IP Address</td>'
        f'<td style="padding:6px 0;color:#0f172a;font-size:13px;font-weight:500;">{html_lib.escape(ip_address)}</td></tr>'
        if ip_address
        else ""
    )
    ua_row = (
        f'<tr><td style="padding:6px 0;color:#64748b;font-size:13px;">Device</td>'
        f'<td style="padding:6px 0;color:#0f172a;font-size:13px;">{html_lib.escape(user_agent[:140])}</td></tr>'
        if user_agent
        else ""
    )

    html_body = f"""\
<!doctype html>
<html>
<body style="margin:0;padding:24px;background:#f8fafc;font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,sans-serif;">
  <table role="presentation" width="100%" cellspacing="0" cellpadding="0" style="max-width:560px;margin:0 auto;background:#ffffff;border:1px solid #e2e8f0;border-radius:12px;overflow:hidden;">
    <tr>
      <td style="background:#0f172a;padding:20px 24px;">
        <div style="color:#ffffff;font-size:18px;font-weight:700;letter-spacing:-0.01em;">Z Cloud Voice</div>
        <div style="color:#94a3b8;font-size:12px;margin-top:2px;">Sign-In Security Alert</div>
      </td>
    </tr>
    <tr>
      <td style="padding:24px;">
        <p style="margin:0 0 14px;color:#0f172a;font-size:15px;line-height:1.5;">
          We detected a new sign-in to your <strong>{esc_portal}</strong> account.
        </p>
        <table role="presentation" width="100%" cellspacing="0" cellpadding="0" style="background:#f8fafc;border:1px solid #e2e8f0;border-radius:8px;padding:12px 16px;margin-bottom:18px;">
          <tr><td style="padding:6px 0;color:#64748b;font-size:13px;width:110px;">Account</td><td style="padding:6px 0;color:#0f172a;font-size:13px;font-weight:600;">{esc_email}</td></tr>
          <tr><td style="padding:6px 0;color:#64748b;font-size:13px;">Method</td><td style="padding:6px 0;color:#0f172a;font-size:13px;font-weight:500;">{esc_method}</td></tr>
          <tr><td style="padding:6px 0;color:#64748b;font-size:13px;">Time</td><td style="padding:6px 0;color:#0f172a;font-size:13px;">{esc_ts}</td></tr>
          {ip_row}
          {ua_row}
        </table>
        <p style="margin:0 0 8px;color:#475569;font-size:13px;line-height:1.5;">
          If this was you, no action is required.
        </p>
        <p style="margin:0;color:#b91c1c;font-size:13px;line-height:1.5;">
          If you did not recognize this activity, please contact
          <a href="mailto:{esc_support}" style="color:#b91c1c;font-weight:600;">{esc_support}</a> immediately.
        </p>
      </td>
    </tr>
    <tr>
      <td style="padding:14px 24px;background:#f8fafc;border-top:1px solid #e2e8f0;color:#64748b;font-size:12px;">
        Sent by Z Cloud Digitech Security · {esc_support}
      </td>
    </tr>
  </table>
</body>
</html>"""
    return subject, text_body, html_body


async def send_signin_alert(
    *,
    recipient_email: str,
    method: str,
    portal: str = "customer",
    ip_address: str | None = None,
    user_agent: str | None = None,
) -> None:
    if not recipient_email:
        return
    try:
        subject, text_body, html_body = build_signin_alert_email(
            recipient_email=recipient_email,
            method=method,
            portal=portal,
            ip_address=ip_address,
            user_agent=user_agent,
        )
        res = await mailer.send_email(recipient_email, subject, text_body, html=html_body)
        if not res.sent and res.error != "SMTP is not configured":
            logger.warning("Security alert email to {} failed: {}", recipient_email, res.error)
    except Exception as exc:
        logger.warning("Security alert email failed: {}", type(exc).__name__)


def schedule_signin_alert(
    *,
    recipient_email: str | None,
    method: str,
    portal: str = "customer",
    ip_address: str | None = None,
    user_agent: str | None = None,
) -> None:
    """Fire-and-forget non-blocking Sign-In Security Alert task."""
    if not recipient_email:
        return
    try:
        loop = asyncio.get_running_loop()
        loop.create_task(
            send_signin_alert(
                recipient_email=recipient_email,
                method=method,
                portal=portal,
                ip_address=ip_address,
                user_agent=user_agent,
            )
        )
    except RuntimeError:
        pass
