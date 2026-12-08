"""Meta WhatsApp Cloud API sender for one-time codes (authentication template)."""

from __future__ import annotations

import httpx

from api import constants


class WhatsAppError(Exception):
    pass


def is_configured() -> bool:
    return bool(
        constants.WHATSAPP_PHONE_NUMBER_ID
        and constants.WHATSAPP_ACCESS_TOKEN
        and constants.WHATSAPP_OTP_TEMPLATE_NAME
    )


def build_payload(phone_e164: str, code: str) -> dict:
    components: list[dict] = [{"type": "body", "parameters": [{"type": "text", "text": code}]}]
    if constants.WHATSAPP_OTP_TEMPLATE_HAS_BUTTON:
        # Authentication templates carry the code again for the "copy code" button.
        components.append(
            {"type": "button", "sub_type": "url", "index": "0", "parameters": [{"type": "text", "text": code}]}
        )
    return {
        "messaging_product": "whatsapp",
        "to": phone_e164.lstrip("+"),
        "type": "template",
        "template": {
            "name": constants.WHATSAPP_OTP_TEMPLATE_NAME,
            "language": {"code": constants.WHATSAPP_OTP_TEMPLATE_LANGUAGE},
            "components": components,
        },
    }


async def send_otp(phone_e164: str, code: str) -> None:
    """Raises WhatsAppError if Meta did not accept the message. The code is never logged."""
    if not is_configured():
        raise WhatsAppError("WhatsApp is not configured")
    url = f"{constants.WHATSAPP_GRAPH_BASE}/{constants.WHATSAPP_PHONE_NUMBER_ID}/messages"
    try:
        async with httpx.AsyncClient(timeout=15) as client:
            resp = await client.post(
                url,
                json=build_payload(phone_e164, code),
                headers={"Authorization": f"Bearer {constants.WHATSAPP_ACCESS_TOKEN}"},
            )
    except httpx.HTTPError as exc:
        raise WhatsAppError(f"Could not reach WhatsApp: {type(exc).__name__}") from exc
    if resp.status_code >= 400:
        raise WhatsAppError(f"WhatsApp rejected the message (HTTP {resp.status_code})")


def build_alert_payload(phone_e164: str, text: str) -> dict:
    """Template message when WHATSAPP_ALERT_TEMPLATE_NAME is set (works any time, one body
    variable); otherwise a plain text message (Meta only delivers those inside a 24h window)."""
    to = phone_e164.lstrip("+")
    if constants.WHATSAPP_ALERT_TEMPLATE_NAME:
        return {
            "messaging_product": "whatsapp", "to": to, "type": "template",
            "template": {
                "name": constants.WHATSAPP_ALERT_TEMPLATE_NAME,
                "language": {"code": constants.WHATSAPP_OTP_TEMPLATE_LANGUAGE},
                "components": [{"type": "body", "parameters": [{"type": "text", "text": text[:900]}]}],
            },
        }
    return {"messaging_product": "whatsapp", "to": to, "type": "text", "text": {"body": text[:4000]}}


async def send_alert(phone_e164: str, text: str) -> None:
    """Raises WhatsAppError on failure. Same credentials as the OTP sender."""
    if not (constants.WHATSAPP_PHONE_NUMBER_ID and constants.WHATSAPP_ACCESS_TOKEN):
        raise WhatsAppError("WhatsApp is not configured")
    url = f"{constants.WHATSAPP_GRAPH_BASE}/{constants.WHATSAPP_PHONE_NUMBER_ID}/messages"
    try:
        async with httpx.AsyncClient(timeout=15) as client:
            resp = await client.post(
                url, json=build_alert_payload(phone_e164, text),
                headers={"Authorization": f"Bearer {constants.WHATSAPP_ACCESS_TOKEN}"},
            )
    except httpx.HTTPError as exc:
        raise WhatsAppError(f"Could not reach WhatsApp: {type(exc).__name__}") from exc
    if resp.status_code >= 400:
        raise WhatsAppError(f"WhatsApp rejected the message (HTTP {resp.status_code})")
