"""Signed outbound webhooks for client endpoints (call.completed, lead.captured, human.escalated)."""

from __future__ import annotations

import hashlib
import hmac
import json
import time

import httpx
from loguru import logger

from api.db import db_client
from api.services.security.outbound_url import (
    SsrfError,
    assert_public_destination,
    pinned_transport,
)

EVENTS = ("call.completed", "lead.captured", "human.escalated")


def sign(secret: str, timestamp: str, body: bytes) -> str:
    return hmac.new(
        secret.encode(), timestamp.encode() + b"." + body, hashlib.sha256
    ).hexdigest()


async def dispatch_event(organization_id: int, event: str, data: dict) -> int:
    """Best-effort delivery to every active endpoint subscribed to ``event``. Returns successes."""
    endpoints = await db_client.webhook_endpoint_list(
        organization_id, event=event, with_secret=True
    )
    if not endpoints:
        return 0
    body = json.dumps({"event": event, "data": data}, default=str).encode()
    ok = 0
    async with httpx.AsyncClient(timeout=10, transport=pinned_transport()) as client:
        for ep in endpoints:
            ts = str(int(time.time()))
            try:  # re-resolved at delivery time: DNS may have changed since registration
                await assert_public_destination(ep["url"])
            except SsrfError:
                logger.warning(
                    "Webhook {} blocked: destination is not public", ep["id"]
                )
                continue
            try:
                resp = await client.post(
                    ep["url"],
                    content=body,
                    headers={
                        "Content-Type": "application/json",
                        "X-ZCloud-Event": event,
                        "X-ZCloud-Timestamp": ts,
                        "X-ZCloud-Signature": sign(ep["secret"], ts, body),
                    },
                )
                if resp.status_code < 400:
                    ok += 1
                else:
                    logger.warning(
                        "Webhook {} returned HTTP {}", ep["id"], resp.status_code
                    )
            except httpx.HTTPError as exc:
                logger.warning("Webhook {} failed: {}", ep["id"], type(exc).__name__)
    return ok
