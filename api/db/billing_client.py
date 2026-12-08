"""Persistence for Z Cloud Voice billing (plans, Razorpay orders, webhook idempotency) and
WhatsApp phone OTP. Business rules live in api/billing/ and api/auth_phone/."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert

from api.db.base_client import BaseDBClient
from api.db.models import (
    BillingOrderModel,
    BillingPlanModel,
    BillingWebhookEventModel,
    OrganizationModel,
    OtpCodeModel,
    UserModel,
)


def _plan_dict(p: BillingPlanModel) -> dict[str, Any]:
    return {
        "id": p.id, "name": p.name, "description": p.description, "amount_minor": p.amount_minor,
        "currency": p.currency, "validity_days": p.validity_days,
        "monthly_minutes_quota": p.monthly_minutes_quota, "is_active": p.is_active, "sort_order": p.sort_order,
    }


def _order_dict(o: BillingOrderModel) -> dict[str, Any]:
    return {
        "id": o.id, "organization_id": o.organization_id, "plan_id": o.plan_id,
        "razorpay_order_id": o.razorpay_order_id, "razorpay_payment_id": o.razorpay_payment_id,
        "amount_minor": o.amount_minor, "currency": o.currency, "status": o.status,
        "paid_at": o.paid_at, "created_at": o.created_at,
    }


class BillingClient(BaseDBClient):
    # ------------------------------------------------------------------ plans
    async def billing_list_plans(self, *, active_only: bool) -> list[dict[str, Any]]:
        async with self.async_session() as session:
            q = select(BillingPlanModel).order_by(BillingPlanModel.sort_order, BillingPlanModel.id)
            if active_only:
                q = q.where(BillingPlanModel.is_active.is_(True))
            return [_plan_dict(p) for p in (await session.execute(q)).scalars().all()]

    async def billing_get_plan(self, plan_id: int) -> dict[str, Any] | None:
        async with self.async_session() as session:
            plan = await session.get(BillingPlanModel, plan_id)
            return _plan_dict(plan) if plan else None

    async def billing_create_plan(self, **fields: Any) -> dict[str, Any]:
        async with self.async_session() as session:
            plan = BillingPlanModel(**fields)
            session.add(plan)
            await session.commit()
            await session.refresh(plan)
            return _plan_dict(plan)

    async def billing_update_plan(self, plan_id: int, **fields: Any) -> dict[str, Any] | None:
        async with self.async_session() as session:
            plan = await session.get(BillingPlanModel, plan_id)
            if not plan:
                return None
            for key, value in fields.items():
                setattr(plan, key, value)
            await session.commit()
            await session.refresh(plan)
            return _plan_dict(plan)

    # ----------------------------------------------------------------- orders
    async def billing_create_order(
        self, *, organization_id: int, plan_id: int, user_id: int | None, razorpay_order_id: str,
        amount_minor: int, currency: str,
    ) -> dict[str, Any]:
        async with self.async_session() as session:
            order = BillingOrderModel(
                organization_id=organization_id, plan_id=plan_id, created_by_user_id=user_id,
                razorpay_order_id=razorpay_order_id, amount_minor=amount_minor, currency=currency, status="CREATED",
            )
            session.add(order)
            await session.commit()
            await session.refresh(order)
            return _order_dict(order)

    async def billing_get_order(self, razorpay_order_id: str) -> dict[str, Any] | None:
        async with self.async_session() as session:
            order = (
                await session.execute(
                    select(BillingOrderModel).where(BillingOrderModel.razorpay_order_id == razorpay_order_id)
                )
            ).scalar_one_or_none()
            return _order_dict(order) if order else None

    async def billing_list_orders(self, *, organization_id: int | None, limit: int, offset: int) -> list[dict[str, Any]]:
        async with self.async_session() as session:
            q = select(BillingOrderModel).order_by(BillingOrderModel.id.desc()).limit(limit).offset(offset)
            if organization_id is not None:
                q = q.where(BillingOrderModel.organization_id == organization_id)
            return [_order_dict(o) for o in (await session.execute(q)).scalars().all()]

    async def billing_settle_order(
        self, razorpay_order_id: str, payment_id: str, *, amount_minor: int | None, now: datetime | None = None
    ) -> dict[str, Any] | None:
        """Atomically mark a CREATED order PAID and grant its plan to the organization.

        Returns None when the order is unknown, already settled, or the paid amount does not match
        (so retries and replays are harmless). A SUSPENDED organization keeps its suspension: only
        PENDING accounts become ACTIVE here."""
        now = now or datetime.now(UTC)
        async with self.async_session() as session:
            order = (
                await session.execute(
                    select(BillingOrderModel)
                    .where(BillingOrderModel.razorpay_order_id == razorpay_order_id)
                    .with_for_update()
                )
            ).scalar_one_or_none()
            if order is None or order.status != "CREATED":
                return None
            if amount_minor is not None and amount_minor != order.amount_minor:
                return None
            plan = await session.get(BillingPlanModel, order.plan_id)
            org = (
                await session.execute(
                    select(OrganizationModel).where(OrganizationModel.id == order.organization_id).with_for_update()
                )
            ).scalar_one()
            base = org.plan_expires_at if org.plan_expires_at and org.plan_expires_at > now else now
            org.plan_name = plan.name
            org.monthly_minutes_quota = plan.monthly_minutes_quota
            org.plan_expires_at = base + timedelta(days=plan.validity_days)
            previous = org.account_status
            if previous == "PENDING":
                org.account_status = "ACTIVE"
            order.status, order.razorpay_payment_id, order.paid_at = "PAID", payment_id, now
            result = {
                "organization_id": org.id, "order_id": order.id, "plan_name": plan.name,
                "amount_minor": order.amount_minor, "currency": order.currency,
                "plan_expires_at": org.plan_expires_at, "previous_status": previous,
                "account_status": org.account_status, "razorpay_payment_id": payment_id,
            }
            await session.commit()  # read everything above first: commit expires ORM attributes
            return result

    async def billing_record_webhook_event(self, event_id: str, event_type: str) -> bool:
        """True the first time an event id is seen, False for a replay."""
        async with self.async_session() as session:
            result = await session.execute(
                pg_insert(BillingWebhookEventModel)
                .values(event_id=event_id, event_type=event_type, created_at=datetime.now(UTC))
                .on_conflict_do_nothing(index_elements=["event_id"])
            )
            await session.commit()
            return result.rowcount == 1

    # ------------------------------------------------------- organization view
    async def billing_get_org(self, org_id: int) -> dict[str, Any] | None:
        async with self.async_session() as session:
            org = await session.get(OrganizationModel, org_id)
            if not org:
                return None
            return {
                "id": org.id, "account_status": org.account_status, "plan_name": org.plan_name,
                "plan_expires_at": org.plan_expires_at, "monthly_minutes_quota": org.monthly_minutes_quota,
                "assigned_plan_id": org.assigned_plan_id,
            }

    async def billing_set_assigned_plan(self, org_id: int, plan_id: int | None) -> bool:
        async with self.async_session() as session:
            result = await session.execute(
                update(OrganizationModel).where(OrganizationModel.id == org_id).values(assigned_plan_id=plan_id)
            )
            await session.commit()
            return result.rowcount == 1

    async def billing_org_owner_email(self, org_id: int) -> str | None:
        """E-mail of the earliest user in the organization, used for greeting e-mails."""
        async with self.async_session() as session:
            row = (
                await session.execute(
                    select(UserModel.email)
                    .where(UserModel.selected_organization_id == org_id, UserModel.email.is_not(None))
                    .order_by(UserModel.id)
                    .limit(1)
                )
            ).first()
            return row[0] if row else None

    async def billing_org_label(self, org_id: int) -> str | None:
        """Human-readable organization label (its provider id) for sheets and alerts."""
        async with self.async_session() as session:
            return (
                await session.execute(select(OrganizationModel.provider_id).where(OrganizationModel.id == org_id))
            ).scalar_one_or_none()

    async def billing_org_owner_phone(self, org_id: int) -> str | None:
        async with self.async_session() as session:
            row = (
                await session.execute(
                    select(UserModel.phone_number)
                    .where(UserModel.selected_organization_id == org_id, UserModel.phone_number.is_not(None))
                    .order_by(UserModel.id)
                    .limit(1)
                )
            ).first()
            return row[0] if row else None

    # -------------------------------------------------------------- phone OTP
    async def otp_get_user_by_phone(self, phone: str) -> dict[str, Any] | None:
        async with self.async_session() as session:
            user = (
                await session.execute(select(UserModel).where(UserModel.phone_number == phone))
            ).scalar_one_or_none()
            if not user:
                return None
            return {"id": user.id, "email": user.email, "selected_organization_id": user.selected_organization_id,
                    "provider_id": user.provider_id}

    async def otp_set_user_phone(self, user_id: int, phone: str) -> bool:
        """False when the number already belongs to a different account."""
        async with self.async_session() as session:
            taken = (
                await session.execute(
                    select(UserModel.id).where(UserModel.phone_number == phone, UserModel.id != user_id)
                )
            ).first()
            if taken:
                return False
            await session.execute(update(UserModel).where(UserModel.id == user_id).values(phone_number=phone))
            await session.commit()
            return True

    async def otp_count_recent(self, phone: str, since: datetime) -> int:
        async with self.async_session() as session:
            return (
                await session.execute(
                    select(func.count()).select_from(OtpCodeModel).where(
                        OtpCodeModel.phone_number == phone, OtpCodeModel.created_at >= since
                    )
                )
            ).scalar_one()

    async def otp_latest_created_at(self, phone: str) -> datetime | None:
        async with self.async_session() as session:
            return (
                await session.execute(
                    select(func.max(OtpCodeModel.created_at)).where(OtpCodeModel.phone_number == phone)
                )
            ).scalar_one()

    async def otp_create(
        self, *, phone: str, purpose: str, user_id: int | None, code_hash: str, expires_at: datetime
    ) -> int:
        async with self.async_session() as session:
            # A new code invalidates older unused ones for the same number and purpose.
            await session.execute(
                update(OtpCodeModel)
                .where(OtpCodeModel.phone_number == phone, OtpCodeModel.purpose == purpose,
                       OtpCodeModel.consumed_at.is_(None))
                .values(consumed_at=datetime.now(UTC))
            )
            otp = OtpCodeModel(phone_number=phone, purpose=purpose, user_id=user_id, code_hash=code_hash,
                               expires_at=expires_at, attempts=0)
            session.add(otp)
            await session.commit()
            await session.refresh(otp)
            return otp.id

    async def otp_get_active(self, phone: str, purpose: str, now: datetime) -> dict[str, Any] | None:
        async with self.async_session() as session:
            otp = (
                await session.execute(
                    select(OtpCodeModel)
                    .where(OtpCodeModel.phone_number == phone, OtpCodeModel.purpose == purpose,
                           OtpCodeModel.consumed_at.is_(None), OtpCodeModel.expires_at > now)
                    .order_by(OtpCodeModel.id.desc())
                    .limit(1)
                )
            ).scalar_one_or_none()
            if not otp:
                return None
            return {"id": otp.id, "code_hash": otp.code_hash, "attempts": otp.attempts, "user_id": otp.user_id}

    async def otp_bump_attempts(self, otp_id: int) -> int:
        async with self.async_session() as session:
            otp = await session.get(OtpCodeModel, otp_id)
            otp.attempts += 1
            attempts = otp.attempts
            await session.commit()
            return attempts

    async def otp_consume(self, otp_id: int) -> bool:
        """Single use: True only for the call that actually consumed the code."""
        async with self.async_session() as session:
            result = await session.execute(
                update(OtpCodeModel)
                .where(OtpCodeModel.id == otp_id, OtpCodeModel.consumed_at.is_(None))
                .values(consumed_at=datetime.now(UTC))
            )
            await session.commit()
            return result.rowcount == 1

    async def otp_discard(self, otp_id: int) -> None:
        """Used when WhatsApp delivery failed, so the unusable code does not count toward limits."""
        async with self.async_session() as session:
            otp = await session.get(OtpCodeModel, otp_id)
            if otp:
                await session.delete(otp)
                await session.commit()
