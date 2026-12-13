"""Client billing API: /api/v1/billing/..."""

from __future__ import annotations

import json
import os
import time
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from loguru import logger
from pydantic import BaseModel, Field

from api.billing import razorpay, service
from api.billing.service import BillingError
from api.db import db_client
from api.db.models import UserModel
from api.services.auth.depends import get_user

router = APIRouter(prefix="/billing", tags=["billing"])


def _org_id(user: UserModel) -> int:
    if user.selected_organization_id is None:
        raise HTTPException(status_code=400, detail="No organization selected")
    return user.selected_organization_id


@router.get("/me")
async def billing_me(user: UserModel = Depends(get_user)) -> dict[str, Any]:
    """Always available, even while the account is unpaid (PENDING)."""
    try:
        return await service.billing_overview(_org_id(user))
    except BillingError as e:
        raise HTTPException(status_code=e.status_code, detail=e.message)


class CreateOrderRequest(BaseModel):
    plan_id: int


@router.post("/razorpay/create-order")
async def create_order(body: CreateOrderRequest, user: UserModel = Depends(get_user)) -> dict[str, Any]:
    try:
        return await service.create_checkout_order(user, body.plan_id)
    except BillingError as e:
        raise HTTPException(status_code=e.status_code, detail=e.message)


class VerifyRequest(BaseModel):
    razorpay_order_id: str = Field(max_length=64)
    razorpay_payment_id: str = Field(max_length=64)
    razorpay_signature: str = Field(max_length=256)


@router.post("/razorpay/verify")
async def verify_payment(body: VerifyRequest, user: UserModel = Depends(get_user)) -> dict[str, Any]:
    """Called by the browser right after Checkout. The webhook is the safety net if this never arrives."""
    org_id = _org_id(user)
    order = await db_client.billing_get_order(body.razorpay_order_id)
    if order is None or order["organization_id"] != org_id:
        raise HTTPException(status_code=404, detail="Order not found")
    if not razorpay.verify_checkout_signature(body.razorpay_order_id, body.razorpay_payment_id, body.razorpay_signature):
        raise HTTPException(status_code=400, detail="Payment signature could not be verified")
    await service.settle_payment(body.razorpay_order_id, body.razorpay_payment_id, amount_minor=None)
    return await service.billing_overview(org_id)


@router.post("/razorpay/webhook")
async def razorpay_webhook(request: Request) -> dict[str, str]:
    """HMAC-SHA256 verified over the raw body with RAZORPAY_WEBHOOK_SECRET."""
    if not razorpay.webhook_configured():
        raise HTTPException(status_code=503, detail="Razorpay webhook is not configured")
    raw = await request.body()
    if not razorpay.verify_webhook_signature(raw, request.headers.get("X-Razorpay-Signature")):
        raise HTTPException(status_code=400, detail="Invalid signature")
    try:
        payload = json.loads(raw)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid JSON")

    # created_at is inside the signed body, so it cannot be altered by whoever replays the request.
    tolerance = int(os.getenv("RAZORPAY_WEBHOOK_TOLERANCE_SECONDS", "300"))
    created_at = payload.get("created_at") if isinstance(payload, dict) else None
    if not isinstance(created_at, (int, float)) or abs(time.time() - created_at) > tolerance:
        raise HTTPException(status_code=400, detail="Stale or missing event timestamp")

    event_type = str(payload.get("event", ""))
    event_id = request.headers.get("X-Razorpay-Event-Id")
    if event_type not in ("payment.captured", "order.paid"):
        return {"status": "ignored"}

    entities = (payload.get("payload") or {})
    payment = (entities.get("payment") or {}).get("entity") or {}
    order = (entities.get("order") or {}).get("entity") or {}
    order_id = payment.get("order_id") or order.get("id")
    payment_id = payment.get("id")
    amount = payment.get("amount") if payment else order.get("amount_paid")
    if not (order_id and payment_id):
        logger.warning("Razorpay webhook {} without order/payment id", event_type)
        return {"status": "ignored"}
    # Settlement is idempotent, so a Razorpay retry after a crash is safe; the event id is only
    # logged once processing succeeded (never before, or a failure would swallow the retry).
    settled = await service.settle_payment(str(order_id), str(payment_id), amount_minor=amount)
    if event_id:
        await db_client.billing_record_webhook_event(event_id, event_type)
    return {"status": "activated" if settled else "noop"}
