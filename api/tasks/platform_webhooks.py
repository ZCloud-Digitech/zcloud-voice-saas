"""ARQ tasks for the Z Cloud Voice platform event bus (webhook delivery + billing watch)."""

from loguru import logger

from api.hq.billing_watch import emit_billing_expiring, emit_quota_low, lock_expired_plans
from api.hq.events import deliver_delivery, sweep_due_deliveries


async def deliver_platform_webhook(_ctx, delivery_id: int):
    result = await deliver_delivery(delivery_id)
    logger.debug("platform webhook delivery {} -> {}", delivery_id, result)
    return result


async def sweep_platform_webhooks(_ctx):
    """Safety net: re-enqueue due deliveries whose ARQ job was lost."""
    return await sweep_due_deliveries()


async def check_platform_billing(_ctx):
    """Hourly: emit billing.expiring and api.quota_low once per condition."""
    expiring = await emit_billing_expiring()
    low = await emit_quota_low()
    locked = await lock_expired_plans()
    if expiring or low or locked:
        logger.info("billing watch: {} expiring, {} quota_low, {} locked", expiring, low, locked)
    return {"expiring": expiring, "quota_low": low, "locked": locked}
