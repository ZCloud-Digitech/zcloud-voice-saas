"""Non-blocking Google Sheets live sync (service account).

Callers use ``record_auth`` / ``record_billing``: they only put a row on an in-memory queue and
return, so a slow or failing Google API can never delay or break a login, signup or payment.
One background worker drains the queue with retries. Not configured = rows are dropped silently.

Sheet 1 (``GSHEET_AUTH_LOG_ID``, tab ``Auth_Analytics``):
    timestamp | event | method | email | phone | organization
Sheet 2 (``GSHEET_BILLING_LOG_ID``, tab ``Billing_Ledger``):
    timestamp | customer | organization | plan | amount | currency | payment_id | source | expiry_date
"""

from __future__ import annotations

import asyncio
import json
import os
from datetime import UTC, datetime
from typing import Any

import httpx
from loguru import logger

from api import constants

AUTH_TAB = "Auth_Analytics"
BILLING_TAB = "Billing_Ledger"
SHEETS_API = "https://sheets.googleapis.com/v4/spreadsheets"
SCOPE = "https://www.googleapis.com/auth/spreadsheets"
MAX_ATTEMPTS = 4
QUEUE_LIMIT = 5000

_queue: asyncio.Queue | None = None
_worker: asyncio.Task | None = None
_creds: Any = None


def _load_info() -> dict[str, Any] | None:
    raw = (constants.GOOGLE_SERVICE_ACCOUNT_JSON or "").strip()
    if not raw:
        return None
    if not raw.startswith("{") and os.path.isfile(raw):
        with open(raw, encoding="utf-8") as fh:
            raw = fh.read()
    return json.loads(raw)


def is_configured() -> bool:
    return bool(constants.GOOGLE_SERVICE_ACCOUNT_JSON and (constants.GSHEET_AUTH_LOG_ID or constants.GSHEET_BILLING_LOG_ID))


def _token_blocking() -> str:
    global _creds
    from google.auth.transport.requests import Request
    from google.oauth2 import service_account

    if _creds is None:
        _creds = service_account.Credentials.from_service_account_info(_load_info(), scopes=[SCOPE])
    if not _creds.valid:
        _creds.refresh(Request())
    return _creds.token


async def _append(spreadsheet_id: str, tab: str, row: list[Any]) -> None:
    token = await asyncio.to_thread(_token_blocking)
    url = f"{SHEETS_API}/{spreadsheet_id}/values/{tab}!A:Z:append"
    async with httpx.AsyncClient(timeout=15) as client:
        resp = await client.post(
            url,
            params={"valueInputOption": "USER_ENTERED", "insertDataOption": "INSERT_ROWS"},
            json={"values": [row]},
            headers={"Authorization": f"Bearer {token}"},
        )
    if resp.status_code >= 400:
        raise RuntimeError(f"Sheets append failed (HTTP {resp.status_code})")


# Injectable for tests.
sheets_deps = {"append": _append}


async def _run_worker(queue: asyncio.Queue) -> None:
    while True:
        spreadsheet_id, tab, row = await queue.get()
        try:
            for attempt in range(1, MAX_ATTEMPTS + 1):
                try:
                    await sheets_deps["append"](spreadsheet_id, tab, row)
                    break
                except Exception as exc:  # noqa: BLE001 - sync must never crash the worker
                    if attempt == MAX_ATTEMPTS:
                        logger.warning("Sheets sync dropped a {} row: {}", tab, type(exc).__name__)
                    else:
                        await asyncio.sleep(min(2**attempt, 15))
        finally:
            queue.task_done()


def _ensure_worker() -> asyncio.Queue:
    global _queue, _worker
    loop = asyncio.get_running_loop()
    if _queue is None or _worker is None or _worker.done() or _worker.get_loop() is not loop:
        _queue = asyncio.Queue(maxsize=QUEUE_LIMIT)
        _worker = loop.create_task(_run_worker(_queue))
    return _queue


def _enqueue(spreadsheet_id: str, tab: str, row: list[Any]) -> bool:
    if not (constants.GOOGLE_SERVICE_ACCOUNT_JSON and spreadsheet_id):
        return False
    try:
        _ensure_worker().put_nowait((spreadsheet_id, tab, row))
        return True
    except Exception:  # noqa: BLE001 - full queue or no running loop: drop, never raise
        logger.warning("Sheets sync queue unavailable; dropped a {} row", tab)
        return False


def _now() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%d %H:%M:%S UTC")


def _cell(value: Any) -> str:
    """Text cell; a leading = + - @ would be run as a formula by USER_ENTERED, so neutralise it."""
    text = "" if value is None else str(value)
    return "'" + text if text[:1] in ("=", "+", "-", "@") else text


def record_auth(event: str, *, method: str, email: str | None = None, phone: str | None = None,
                organization: str | None = None) -> bool:
    """event: signup | login | logout. method: email | google | whatsapp_otp."""
    return _enqueue(
        constants.GSHEET_AUTH_LOG_ID, AUTH_TAB,
        [_now(), event, method, _cell(email), _cell(phone), _cell(organization)],
    )


def record_billing(*, customer: str | None, organization: str | None, plan: str | None,
                   amount_minor: int | None, currency: str | None, payment_id: str | None,
                   source: str, expiry: datetime | None) -> bool:
    amount = "" if amount_minor is None else f"{amount_minor / 100:.2f}"
    return _enqueue(
        constants.GSHEET_BILLING_LOG_ID, BILLING_TAB,
        [_now(), _cell(customer), _cell(organization), _cell(plan), amount, currency or "",
         _cell(payment_id), source, expiry.strftime("%Y-%m-%d") if expiry else ""],
    )


async def flush(timeout: float = 5) -> None:
    """Wait for queued rows (tests / graceful shutdown)."""
    if _queue is not None:
        await asyncio.wait_for(_queue.join(), timeout)


# ---- helpers resolving who/where for a user or org (read-only, never raise) --------------


async def record_auth_for_user(event: str, method: str, user: Any) -> None:
    try:
        org = None
        if getattr(user, "selected_organization_id", None):
            org = await _org_label(user.selected_organization_id)
        record_auth(event, method=method, email=getattr(user, "email", None),
                    phone=getattr(user, "phone_number", None), organization=org)
    except Exception:  # noqa: BLE001
        logger.exception("record_auth_for_user failed")


async def _org_label(org_id: int) -> str | None:
    from api.db import db_client

    return await db_client.billing_org_label(org_id)


async def record_billing_for_org(org_id: int, *, plan: str | None, amount_minor: int | None, currency: str | None,
                                 payment_id: str | None, source: str, expiry: datetime | None) -> None:
    try:
        from api.db import db_client

        customer = await db_client.billing_org_owner_email(org_id)
        record_billing(customer=customer, organization=await _org_label(org_id), plan=plan, amount_minor=amount_minor,
                       currency=currency, payment_id=payment_id, source=source, expiry=expiry)
    except Exception:  # noqa: BLE001
        logger.exception("record_billing_for_org failed")
