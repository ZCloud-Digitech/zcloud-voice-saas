"""Minimal SMTP sender for invites. Never claims success it cannot prove."""

import asyncio
import smtplib
from dataclasses import dataclass
from email.message import EmailMessage

from loguru import logger

from api import constants


@dataclass
class MailResult:
    sent: bool
    error: str | None = None


def smtp_configured() -> bool:
    return bool(constants.SMTP_HOST and constants.SMTP_FROM)


def _send_blocking(to: str, subject: str, text: str, html: str | None) -> None:
    msg = EmailMessage()
    msg["From"] = constants.SMTP_FROM
    msg["To"] = to
    msg["Subject"] = subject
    msg["Reply-To"] = constants.SUPPORT_EMAIL
    msg.set_content(text)
    if html:
        msg.add_alternative(html, subtype="html")
    with smtplib.SMTP(constants.SMTP_HOST, constants.SMTP_PORT, timeout=15) as smtp:
        if constants.SMTP_STARTTLS:
            smtp.starttls()
        if constants.SMTP_USER:
            smtp.login(constants.SMTP_USER, constants.SMTP_PASSWORD)
        smtp.send_message(msg)


# Injectable for tests.
mail_deps = {"send": _send_blocking}


async def send_email(to: str, subject: str, text: str, html: str | None = None) -> MailResult:
    if not smtp_configured():
        return MailResult(sent=False, error="SMTP is not configured")
    try:
        await asyncio.to_thread(mail_deps["send"], to, subject, text, html)
        return MailResult(sent=True)
    except Exception as exc:
        logger.warning("invite e-mail to {} failed: {}", to, exc)
        return MailResult(sent=False, error=f"{type(exc).__name__}: {exc}"[:400])
