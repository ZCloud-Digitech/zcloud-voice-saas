"""Internal event bus + signed webhook dispatcher.

Core code calls ``publish_event(type, organization_id, data)``. That:
  1. stores the event (platform_events),
  2. calls in-process subscribers (``subscribe``),
  3. fans out one delivery row per enabled webhook endpoint that subscribed to the type,
     and enqueues an ARQ job per delivery.

Publishing never raises into business code: a failure is logged and swallowed, so an
automation problem can never break a signup, a call or a billing action.

Webhook contract (verify in n8n with a Code node, see docs/n8n-webhooks.md):
  POST <endpoint url>   Content-Type: application/json
  X-ZCloud-Event:      call.completed
  X-ZCloud-Delivery:   <delivery id>
  X-ZCloud-Timestamp:  <unix seconds>
  X-ZCloud-Signature:  sha256=<hex HMAC-SHA256(secret, f"{timestamp}.{raw_body}")>
Reject requests whose timestamp is more than 5 minutes old (replay protection).
"""

from __future__ import annotations

import hashlib
import hmac
import json
import secrets
import time
from datetime import UTC, datetime, timedelta
from typing import Any, Awaitable, Callable

from loguru import logger

from api.db import db_client

EVENT_TYPES = (
    "tenant.onboarded",
    "billing.activated",
    "billing.expiring",
    "billing.expired",
    "ai.fallback",
    "api.quota_low",
    "call.completed",
    "demo.requested",
    "webhook.test",  # sent only to the endpoint being tested
)

# Retry schedule (seconds after the failed attempt); 6 attempts in total.
RETRY_DELAYS = (60, 300, 1800, 7200, 43200)
MAX_ATTEMPTS = len(RETRY_DELAYS) + 1
REQUEST_TIMEOUT_SECONDS = 10

Subscriber = Callable[[dict[str, Any]], Awaitable[None]]
_subscribers: dict[str, list[Subscriber]] = {}


def subscribe(event_type: str, handler: Subscriber) -> None:
    """Register an in-process handler for an event type ('*' = all)."""
    _subscribers.setdefault(event_type, []).append(handler)


def clear_subscribers() -> None:  # tests
    _subscribers.clear()


# ----------------------------------------------------------------------------
# Signing
# ----------------------------------------------------------------------------


def new_secret() -> str:
    return "whsec_" + secrets.token_urlsafe(32)


def sign_payload(secret: str, timestamp: int, body: str) -> str:
    mac = hmac.new(secret.encode("utf-8"), f"{timestamp}.{body}".encode("utf-8"), hashlib.sha256)
    return "sha256=" + mac.hexdigest()


def verify_signature(secret: str, timestamp: int, body: str, signature: str, tolerance: int = 300) -> bool:
    """Reference verifier (also used by tests): constant-time compare + replay window."""
    if abs(time.time() - timestamp) > tolerance:
        return False
    return hmac.compare_digest(sign_payload(secret, timestamp, body), signature)


def build_body(event: dict[str, Any]) -> str:
    created = event.get("created_at")
    return json.dumps(
        {
            "id": event["id"],
            "type": event["type"],
            "created_at": created.isoformat() if hasattr(created, "isoformat") else created,
            "organization_id": event.get("organization_id"),
            "data": event.get("data") or {},
        },
        separators=(",", ":"),
        sort_keys=True,
    )


# ----------------------------------------------------------------------------
# Publish
# ----------------------------------------------------------------------------


async def publish_event(
    event_type: str,
    organization_id: int | None,
    data: dict[str, Any] | None = None,
    only_endpoint_id: int | None = None,
) -> str | None:
    """Publish an event. Returns the event id, or None if publishing failed."""
    try:
        if event_type not in EVENT_TYPES:
            logger.warning("publish_event: unknown event type {}", event_type)
        payload = dict(data or {})
        event_id, delivery_ids = await db_client.hq_insert_event(
            event_type, organization_id, payload, only_endpoint_id
        )
        snapshot = {"id": event_id, "type": event_type, "organization_id": organization_id, "data": payload}
        for handler in [*_subscribers.get(event_type, []), *_subscribers.get("*", [])]:
            try:
                await handler(snapshot)
            except Exception:
                logger.exception("event subscriber failed for {}", event_type)
        for delivery_id in delivery_ids:
            await _enqueue_delivery(delivery_id)
        return event_id
    except Exception:
        logger.exception("publish_event failed for {}", event_type)
        return None


async def _enqueue_delivery(delivery_id: int, defer_seconds: float | None = None) -> None:
    try:
        from api.tasks.arq import enqueue_job
        from api.tasks.function_names import FunctionNames

        kwargs: dict[str, Any] = {}
        if defer_seconds:
            kwargs["_defer_by"] = timedelta(seconds=defer_seconds)
        await enqueue_job(FunctionNames.DELIVER_PLATFORM_WEBHOOK, delivery_id, **kwargs)
    except Exception:
        # The sweeper re-enqueues overdue PENDING deliveries, so this is not lost.
        logger.warning("could not enqueue webhook delivery {}", delivery_id)


# ----------------------------------------------------------------------------
# Delivery (runs inside the ARQ worker; also callable directly in tests)
# ----------------------------------------------------------------------------

HttpPost = Callable[..., Awaitable[tuple[int, str]]]


async def _default_http_post(url: str, body: str, headers: dict[str, str], timeout: float) -> tuple[int, str]:
    import aiohttp

    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=timeout)) as s:
        async with s.post(url, data=body.encode("utf-8"), headers=headers) as resp:
            return resp.status, (await resp.text())[:200]


def validate_webhook_url(url: str) -> None:
    """Admins may only register public http(s) URLs (SSRF guard). Private/localhost targets are
    allowed only with HQ_WEBHOOK_ALLOW_PRIVATE=true (e.g. a self-hosted n8n on the same network)."""
    import ipaddress
    import os
    import socket
    from urllib.parse import urlparse

    parsed = urlparse(url)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise ValueError("Webhook URL must be an http(s) URL")
    if os.getenv("HQ_WEBHOOK_ALLOW_PRIVATE", "false").lower() == "true":
        return
    host = parsed.hostname
    if host.lower() == "localhost":
        raise ValueError("Webhook URL cannot point to localhost")
    try:
        infos = socket.getaddrinfo(host, parsed.port or (443 if parsed.scheme == "https" else 80))
    except socket.gaierror:
        raise ValueError("Webhook URL host does not resolve")
    for info in infos:
        ip = ipaddress.ip_address(info[4][0])
        if (
            ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast
            or ip in ipaddress.ip_network("100.64.0.0/10")
        ):
            raise ValueError(
                "Webhook URL must resolve to a public address "
                "(set HQ_WEBHOOK_ALLOW_PRIVATE=true for a private self-hosted n8n)"
            )


async def deliver_delivery(delivery_id: int, http_post: HttpPost | None = None, now: datetime | None = None) -> str:
    """Attempt one delivery. Returns SUCCESS, FAILED (gave up), PENDING (retry scheduled) or SKIPPED."""
    http_post = http_post or _default_http_post
    now = now or datetime.now(UTC)
    bundle = await db_client.hq_get_delivery_bundle(delivery_id)
    if bundle is None or bundle["status"] != "PENDING":
        return "SKIPPED"
    endpoint, event = bundle["endpoint"], bundle["event"]
    if endpoint is None or event is None or not endpoint["enabled"]:
        await db_client.hq_update_delivery(delivery_id, status="FAILED", last_error="endpoint disabled or removed", next_attempt_at=None)
        return "FAILED"

    body = build_body(event)
    timestamp = int(now.timestamp())
    headers = {
        "Content-Type": "application/json",
        "User-Agent": "ZCloud-Webhooks/1.0",
        "X-ZCloud-Event": event["type"],
        "X-ZCloud-Delivery": str(delivery_id),
        "X-ZCloud-Timestamp": str(timestamp),
        "X-ZCloud-Signature": sign_payload(endpoint["secret"], timestamp, body),
    }
    attempts = bundle["attempts"] + 1
    error: str | None = None
    status_code: int | None = None
    values: dict[str, Any] = {"attempts": attempts}
    try:
        status_code, _ = await http_post(endpoint["url"], body, headers, REQUEST_TIMEOUT_SECONDS)
        if 200 <= status_code < 300:
            values.update(status="SUCCESS", delivered_at=now, next_attempt_at=None, last_error=None)
        else:
            error = f"HTTP {status_code}"
    except Exception as exc:  # network error, timeout...
        error = f"{type(exc).__name__}: {exc}"[:500]
    values["response_status"] = status_code

    retry_in: float | None = None
    if error:
        values["last_error"] = error[:500]
        if attempts >= MAX_ATTEMPTS:
            values.update(status="FAILED", next_attempt_at=None)
        else:
            retry_in = RETRY_DELAYS[attempts - 1]
            values["next_attempt_at"] = now + timedelta(seconds=retry_in)
    await db_client.hq_update_delivery(delivery_id, **values)

    if retry_in is not None:
        await _enqueue_delivery(delivery_id, defer_seconds=retry_in)
        return "PENDING"
    return values.get("status", "FAILED")


async def sweep_due_deliveries(limit: int = 100) -> int:
    """Re-enqueue PENDING deliveries whose time has come (lost ARQ jobs, restarts)."""
    ids = await db_client.hq_due_delivery_ids(datetime.now(UTC), limit)
    for delivery_id in ids:
        await _enqueue_delivery(delivery_id)
    return len(ids)
