"""Persistence for Z Cloud Voice HQ (platform admins, invites, tenant control, demo requests,
audit log, event bus and webhook registry). Business rules live in api/hq/."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import func, select, text, update

from api.db.base_client import BaseDBClient
from api.db.models import (
    DemoRequestModel,
    HqAuditLogModel,
    HqInviteModel,
    OrganizationModel,
    PlatformAdminModel,
    PlatformEventModel,
    PlatformWebhookDeliveryModel,
    PlatformWebhookEndpointModel,
    UserModel,
)


def _admin_dict(a: PlatformAdminModel) -> dict[str, Any]:
    return {"id": a.id, "user_id": a.user_id, "role": a.role, "status": a.status, "created_at": a.created_at}


def _invite_dict(i: HqInviteModel) -> dict[str, Any]:
    return {
        "id": i.id, "kind": i.kind, "email": i.email, "role": i.role,
        "organization_id": i.organization_id, "token_hash": i.token_hash,
        "expires_at": i.expires_at, "accepted_at": i.accepted_at, "revoked_at": i.revoked_at,
        "invited_by_user_id": i.invited_by_user_id, "email_sent_at": i.email_sent_at,
        "email_error": i.email_error, "created_at": i.created_at,
    }


def _endpoint_dict(e: PlatformWebhookEndpointModel) -> dict[str, Any]:
    return {
        "id": e.id, "name": e.name, "url": e.url, "secret": e.secret, "events": list(e.events or []),
        "enabled": e.enabled, "created_at": e.created_at,
    }


_ORG_LIST_SQL = """
SELECT o.id, o.provider_id, o.created_at, o.account_status, o.plan_name, o.plan_expires_at,
       o.monthly_minutes_quota, o.suspended_reason, o.assigned_plan_id,
       (SELECT u.email FROM organization_users ou JOIN users u ON u.id = ou.user_id
         WHERE ou.organization_id = o.id ORDER BY u.id LIMIT 1) AS owner_email,
       COALESCE(m.runs_30d, 0) AS runs_30d,
       COALESCE(m.minutes_30d, 0) AS minutes_30d,
       COALESCE(mm.minutes_month, 0) AS minutes_month
FROM organizations o
LEFT JOIN LATERAL (
  SELECT count(*) AS runs_30d,
         round(COALESCE(sum((wr.usage_info->>'call_duration_seconds')::float), 0) / 60.0) AS minutes_30d
  FROM workflow_runs wr JOIN workflows w ON w.id = wr.workflow_id
  WHERE w.organization_id = o.id AND wr.created_at >= now() - interval '30 days') m ON true
LEFT JOIN LATERAL (
  SELECT round(COALESCE(sum((wr.usage_info->>'call_duration_seconds')::float), 0) / 60.0) AS minutes_month
  FROM workflow_runs wr JOIN workflows w ON w.id = wr.workflow_id
  WHERE w.organization_id = o.id AND wr.created_at >= date_trunc('month', now())) mm ON true
WHERE (CAST(:org_id AS integer) IS NULL OR o.id = :org_id)
  AND (CAST(:status AS text) IS NULL OR o.account_status = :status)
  AND (CAST(:q AS text) IS NULL OR o.provider_id ILIKE :q OR EXISTS (
        SELECT 1 FROM organization_users ou JOIN users u ON u.id = ou.user_id
        WHERE ou.organization_id = o.id AND u.email ILIKE :q))
ORDER BY o.created_at DESC
LIMIT :limit OFFSET :offset
"""

_QUOTA_USAGE_SQL = """
SELECT o.id AS org_id, o.monthly_minutes_quota AS quota,
       round(COALESCE(sum((wr.usage_info->>'call_duration_seconds')::float), 0) / 60.0) AS used
FROM organizations o
LEFT JOIN workflows w ON w.organization_id = o.id
LEFT JOIN workflow_runs wr ON wr.workflow_id = w.id AND wr.created_at >= date_trunc('month', now())
WHERE o.account_status = 'ACTIVE' AND o.monthly_minutes_quota IS NOT NULL AND o.monthly_minutes_quota > 0
GROUP BY o.id, o.monthly_minutes_quota
"""


class HqClient(BaseDBClient):
    # ------------------------------------------------------------------ admins / users
    async def hq_get_admin_by_user_id(self, user_id: int, *, active_only: bool = True) -> dict[str, Any] | None:
        async with self.async_session() as session:
            q = select(PlatformAdminModel).where(PlatformAdminModel.user_id == user_id)
            if active_only:
                q = q.where(PlatformAdminModel.status == "ACTIVE")
            row = (await session.execute(q)).scalar_one_or_none()
            return _admin_dict(row) if row else None

    async def hq_ensure_super_admin(self, user_id: int) -> None:
        async with self.async_session() as session:
            await session.execute(update(UserModel).where(UserModel.id == user_id).values(is_superuser=True))
            admin = (
                await session.execute(select(PlatformAdminModel).where(PlatformAdminModel.user_id == user_id))
            ).scalar_one_or_none()
            if admin is None:
                session.add(PlatformAdminModel(user_id=user_id, role="SUPER_ADMIN", status="ACTIVE"))
            else:
                admin.role, admin.status = "SUPER_ADMIN", "ACTIVE"
            await session.commit()

    async def hq_upsert_partner_admin(self, user_id: int, role: str, invited_by_user_id: int | None) -> None:
        async with self.async_session() as session:
            admin = (
                await session.execute(select(PlatformAdminModel).where(PlatformAdminModel.user_id == user_id))
            ).scalar_one_or_none()
            if admin is None:
                session.add(
                    PlatformAdminModel(user_id=user_id, role=role, status="ACTIVE", invited_by_user_id=invited_by_user_id)
                )
            elif admin.role != "SUPER_ADMIN":
                admin.role, admin.status = role, "ACTIVE"
            await session.commit()

    async def hq_list_admins(self) -> list[dict[str, Any]]:
        async with self.async_session() as session:
            rows = (
                await session.execute(
                    select(PlatformAdminModel, UserModel.email)
                    .join(UserModel, UserModel.id == PlatformAdminModel.user_id)
                    .order_by(PlatformAdminModel.created_at)
                )
            ).all()
            return [{**_admin_dict(a), "email": email} for a, email in rows]

    async def hq_update_admin(self, admin_id: int, *, role: str | None, status: str | None) -> dict[str, Any] | None:
        async with self.async_session() as session:
            admin = await session.get(PlatformAdminModel, admin_id)
            if not admin:
                return None
            if admin.role == "SUPER_ADMIN":
                return {"super_admin": True}
            if role is not None:
                admin.role = role
            if status is not None:
                admin.status = status
            await session.commit()
            await session.refresh(admin)
            return _admin_dict(admin)

    async def hq_set_user_password_hash(self, user_id: int, password_hash: str) -> None:
        async with self.async_session() as session:
            await session.execute(update(UserModel).where(UserModel.id == user_id).values(password_hash=password_hash))
            await session.commit()

    # ------------------------------------------------------------------ invites
    async def hq_create_invite(
        self, *, kind: str, email: str, role: str | None, organization_id: int | None,
        token_hash: str, expires_at: datetime, invited_by_user_id: int | None,
    ) -> int:
        async with self.async_session() as session:
            invite = HqInviteModel(
                kind=kind, email=email, role=role, organization_id=organization_id,
                token_hash=token_hash, expires_at=expires_at, invited_by_user_id=invited_by_user_id,
            )
            session.add(invite)
            await session.commit()
            await session.refresh(invite)
            return invite.id

    async def hq_get_invite_by_hash(self, token_hash: str) -> dict[str, Any] | None:
        async with self.async_session() as session:
            row = (
                await session.execute(select(HqInviteModel).where(HqInviteModel.token_hash == token_hash))
            ).scalar_one_or_none()
            return _invite_dict(row) if row else None

    async def hq_set_invite_email_result(self, invite_id: int, sent: bool, error: str | None) -> None:
        async with self.async_session() as session:
            invite = await session.get(HqInviteModel, invite_id)
            if invite:
                if sent:
                    invite.email_sent_at = datetime.now(UTC)
                else:
                    invite.email_error = (error or "")[:500]
                await session.commit()

    async def hq_mark_invite_accepted(self, invite_id: int) -> None:
        async with self.async_session() as session:
            invite = await session.get(HqInviteModel, invite_id)
            if invite:
                invite.accepted_at = datetime.now(UTC)
                await session.commit()

    async def hq_list_invites(self) -> list[dict[str, Any]]:
        async with self.async_session() as session:
            rows = (
                await session.execute(select(HqInviteModel).order_by(HqInviteModel.created_at.desc()).limit(200))
            ).scalars().all()
            return [_invite_dict(r) for r in rows]

    async def hq_revoke_invite(self, invite_id: int) -> bool:
        async with self.async_session() as session:
            invite = await session.get(HqInviteModel, invite_id)
            if not invite or invite.accepted_at:
                return False
            invite.revoked_at = datetime.now(UTC)
            await session.commit()
            return True

    # ------------------------------------------------------------------ organizations
    async def hq_list_organizations(
        self, *, q: str | None, status: str | None, limit: int, offset: int, org_id: int | None = None
    ) -> list[dict[str, Any]]:
        async with self.async_session() as session:
            rows = (
                await session.execute(
                    text(_ORG_LIST_SQL),
                    {"q": q, "status": status, "limit": limit, "offset": offset, "org_id": org_id},
                )
            ).mappings().all()
            return [dict(r) for r in rows]

    async def hq_get_org_members(self, org_id: int) -> list[dict[str, Any]]:
        async with self.async_session() as session:
            rows = (
                await session.execute(
                    text(
                        "SELECT u.id, u.email, u.created_at FROM organization_users ou "
                        "JOIN users u ON u.id = ou.user_id WHERE ou.organization_id = :id ORDER BY u.id"
                    ),
                    {"id": org_id},
                )
            ).mappings().all()
            return [dict(r) for r in rows]

    async def hq_update_organization(self, org_id: int, **values: Any) -> dict[str, Any] | None:
        async with self.async_session() as session:
            org = await session.get(OrganizationModel, org_id)
            if not org:
                return None
            for key, value in values.items():
                setattr(org, key, value)
            await session.commit()
            await session.refresh(org)
            return {
                "id": org.id, "account_status": org.account_status, "plan_name": org.plan_name,
                "monthly_minutes_quota": org.monthly_minutes_quota, "plan_expires_at": org.plan_expires_at,
            }

    async def hq_get_org_account_status(self, org_id: int) -> str | None:
        async with self.async_session() as session:
            return (
                await session.execute(
                    select(OrganizationModel.account_status).where(OrganizationModel.id == org_id)
                )
            ).scalar_one_or_none()

    async def hq_platform_summary(self) -> dict[str, int]:
        async with self.async_session() as session:
            row = (
                await session.execute(
                    text(
                        """
            SELECT
              (SELECT count(*) FROM organizations) AS organizations,
              (SELECT count(*) FROM organizations WHERE account_status = 'ACTIVE') AS active,
              (SELECT count(*) FROM organizations WHERE account_status = 'SUSPENDED') AS suspended,
              (SELECT count(*) FROM demo_requests WHERE status = 'NEW') AS new_demo_requests,
              (SELECT count(*) FROM workflow_runs WHERE created_at >= now() - interval '30 days') AS runs_30d,
              (SELECT round(COALESCE(sum((usage_info->>'call_duration_seconds')::float), 0) / 60.0)
                 FROM workflow_runs WHERE created_at >= now() - interval '30 days') AS minutes_30d
            """
                    )
                )
            ).mappings().one()
            return {k: (int(v) if v is not None else 0) for k, v in row.items()}

    async def hq_list_calls(self, *, org_id: int | None, limit: int, offset: int) -> list[dict[str, Any]]:
        async with self.async_session() as session:
            rows = (
                await session.execute(
                    text(
                        """
            SELECT wr.id, wr.name, wr.created_at, wr.call_type, wr.mode, wr.is_completed,
                   w.id AS workflow_id, w.name AS workflow_name, w.organization_id,
                   COALESCE((wr.usage_info->>'call_duration_seconds')::float, 0) AS duration_seconds
            FROM workflow_runs wr JOIN workflows w ON w.id = wr.workflow_id
            WHERE (CAST(:org_id AS integer) IS NULL OR w.organization_id = :org_id)
            ORDER BY wr.created_at DESC LIMIT :limit OFFSET :offset
            """
                    ),
                    {"org_id": org_id, "limit": limit, "offset": offset},
                )
            ).mappings().all()
            return [dict(r) for r in rows]

    async def hq_orgs_plan_expiring(self, now: datetime, days: int) -> list[dict[str, Any]]:
        async with self.async_session() as session:
            rows = (
                await session.execute(
                    select(OrganizationModel).where(
                        OrganizationModel.account_status == "ACTIVE",
                        OrganizationModel.plan_expires_at.is_not(None),
                        OrganizationModel.plan_expires_at >= now,
                        OrganizationModel.plan_expires_at <= now + timedelta(days=days),
                    )
                )
            ).scalars().all()
            return [
                {"org_id": o.id, "plan_name": o.plan_name, "plan_expires_at": o.plan_expires_at}
                for o in rows
            ]

    async def hq_orgs_plan_expired(self, cutoff: datetime) -> list[dict[str, Any]]:
        """ACTIVE orgs whose plan ended before ``cutoff`` (now minus the grace period)."""
        async with self.async_session() as session:
            rows = (
                await session.execute(
                    select(OrganizationModel).where(
                        OrganizationModel.account_status == "ACTIVE",
                        OrganizationModel.plan_expires_at.is_not(None),
                        OrganizationModel.plan_expires_at < cutoff,
                    )
                )
            ).scalars().all()
            return [
                {"org_id": o.id, "plan_name": o.plan_name, "plan_expires_at": o.plan_expires_at}
                for o in rows
            ]

    async def hq_orgs_quota_usage(self) -> list[dict[str, Any]]:
        async with self.async_session() as session:
            rows = (await session.execute(text(_QUOTA_USAGE_SQL))).mappings().all()
            return [dict(r) for r in rows]

    # ------------------------------------------------------------------ demo requests
    async def hq_create_demo_request(self, **fields: Any) -> int | None:
        """Returns the new id, or None when the same e-mail submitted in the last 10 minutes."""
        async with self.async_session() as session:
            recent = (
                await session.execute(
                    select(func.count()).select_from(DemoRequestModel).where(
                        DemoRequestModel.email == fields["email"],
                        DemoRequestModel.created_at >= datetime.now(UTC) - timedelta(minutes=10),
                    )
                )
            ).scalar_one()
            if recent:
                return None
            req = DemoRequestModel(status="NEW", **fields)
            session.add(req)
            await session.commit()
            await session.refresh(req)
            return req.id

    async def hq_list_demo_requests(self, status: str | None, limit: int, offset: int) -> list[dict[str, Any]]:
        async with self.async_session() as session:
            q = select(DemoRequestModel).order_by(DemoRequestModel.created_at.desc())
            if status:
                q = q.where(DemoRequestModel.status == status)
            rows = (await session.execute(q.limit(limit).offset(offset))).scalars().all()
            return [
                {"id": r.id, "name": r.name, "email": r.email, "company": r.company, "phone": r.phone,
                 "message": r.message, "country": r.country, "status": r.status, "created_at": r.created_at}
                for r in rows
            ]

    async def hq_update_demo_request(self, request_id: int, status: str, handled_by_user_id: int) -> bool:
        async with self.async_session() as session:
            req = await session.get(DemoRequestModel, request_id)
            if not req:
                return False
            req.status, req.handled_by_user_id = status, handled_by_user_id
            await session.commit()
            return True

    # ------------------------------------------------------------------ audit
    async def hq_add_audit(
        self, *, actor_user_id: int | None, actor_email: str | None, action: str,
        target_type: str | None, target_id: str | None, detail: dict[str, Any],
    ) -> None:
        async with self.async_session() as session:
            session.add(
                HqAuditLogModel(
                    actor_user_id=actor_user_id, actor_email=actor_email, action=action,
                    target_type=target_type, target_id=target_id, detail=detail,
                )
            )
            await session.commit()

    async def hq_list_audit(self, limit: int, offset: int) -> list[dict[str, Any]]:
        async with self.async_session() as session:
            rows = (
                await session.execute(
                    select(HqAuditLogModel).order_by(HqAuditLogModel.created_at.desc()).limit(limit).offset(offset)
                )
            ).scalars().all()
            return [
                {"id": r.id, "actor_email": r.actor_email, "action": r.action, "target_type": r.target_type,
                 "target_id": r.target_id, "detail": r.detail, "created_at": r.created_at}
                for r in rows
            ]

    # ------------------------------------------------------------------ event bus
    async def hq_insert_event(
        self, event_type: str, organization_id: int | None, data: dict[str, Any], only_endpoint_id: int | None = None
    ) -> tuple[str, list[int]]:
        """Store the event and one PENDING delivery per matching enabled endpoint."""
        async with self.async_session() as session:
            event = PlatformEventModel(
                id=str(uuid.uuid4()), type=event_type, organization_id=organization_id, data=data
            )
            session.add(event)
            await session.flush()
            endpoints = (
                await session.execute(
                    select(PlatformWebhookEndpointModel).where(PlatformWebhookEndpointModel.enabled.is_(True))
                )
            ).scalars().all()
            delivery_ids: list[int] = []
            now = datetime.now(UTC)
            for endpoint in endpoints:
                if only_endpoint_id is not None:
                    wanted = endpoint.id == only_endpoint_id
                else:
                    subscribed = endpoint.events or []
                    wanted = "*" in subscribed or event_type in subscribed
                if wanted:
                    delivery = PlatformWebhookDeliveryModel(
                        event_id=event.id, endpoint_id=endpoint.id, status="PENDING", attempts=0, next_attempt_at=now
                    )
                    session.add(delivery)
                    await session.flush()
                    delivery_ids.append(delivery.id)
            event_id = event.id  # read before commit: attributes expire afterwards
            await session.commit()
            return event_id, delivery_ids

    async def hq_event_exists(self, event_type: str, organization_id: int, key: str, value: str) -> bool:
        async with self.async_session() as session:
            rows = (
                await session.execute(
                    select(PlatformEventModel.data).where(
                        PlatformEventModel.type == event_type, PlatformEventModel.organization_id == organization_id
                    )
                )
            ).scalars().all()
            return any((d or {}).get(key) == value for d in rows)

    async def hq_get_delivery_bundle(self, delivery_id: int) -> dict[str, Any] | None:
        async with self.async_session() as session:
            delivery = await session.get(PlatformWebhookDeliveryModel, delivery_id)
            if delivery is None:
                return None
            endpoint = await session.get(PlatformWebhookEndpointModel, delivery.endpoint_id)
            event = await session.get(PlatformEventModel, delivery.event_id)
            return {
                "id": delivery.id, "status": delivery.status, "attempts": delivery.attempts,
                "endpoint": _endpoint_dict(endpoint) if endpoint else None,
                "event": (
                    {"id": event.id, "type": event.type, "organization_id": event.organization_id,
                     "data": event.data or {}, "created_at": event.created_at}
                    if event else None
                ),
            }

    async def hq_update_delivery(self, delivery_id: int, **values: Any) -> None:
        async with self.async_session() as session:
            delivery = await session.get(PlatformWebhookDeliveryModel, delivery_id)
            if delivery:
                for key, value in values.items():
                    setattr(delivery, key, value)
                await session.commit()

    async def hq_due_delivery_ids(self, now: datetime, limit: int) -> list[int]:
        async with self.async_session() as session:
            return list(
                (
                    await session.execute(
                        select(PlatformWebhookDeliveryModel.id)
                        .where(
                            PlatformWebhookDeliveryModel.status == "PENDING",
                            PlatformWebhookDeliveryModel.next_attempt_at <= now,
                        )
                        .order_by(PlatformWebhookDeliveryModel.next_attempt_at)
                        .limit(limit)
                    )
                ).scalars().all()
            )

    async def hq_list_deliveries(
        self, endpoint_id: int | None, status: str | None, limit: int
    ) -> list[dict[str, Any]]:
        async with self.async_session() as session:
            q = (
                select(PlatformWebhookDeliveryModel, PlatformEventModel.type, PlatformWebhookEndpointModel.name)
                .join(PlatformEventModel, PlatformEventModel.id == PlatformWebhookDeliveryModel.event_id)
                .join(PlatformWebhookEndpointModel, PlatformWebhookEndpointModel.id == PlatformWebhookDeliveryModel.endpoint_id)
                .order_by(PlatformWebhookDeliveryModel.created_at.desc())
                .limit(limit)
            )
            if endpoint_id:
                q = q.where(PlatformWebhookDeliveryModel.endpoint_id == endpoint_id)
            if status:
                q = q.where(PlatformWebhookDeliveryModel.status == status)
            rows = (await session.execute(q)).all()
            return [
                {"id": d.id, "event_id": d.event_id, "event_type": etype, "endpoint": ename,
                 "status": d.status, "attempts": d.attempts, "response_status": d.response_status,
                 "last_error": d.last_error, "next_attempt_at": d.next_attempt_at,
                 "delivered_at": d.delivered_at, "created_at": d.created_at}
                for d, etype, ename in rows
            ]

    # ------------------------------------------------------------------ webhook registry
    async def hq_list_webhooks(self) -> list[dict[str, Any]]:
        async with self.async_session() as session:
            rows = (
                await session.execute(select(PlatformWebhookEndpointModel).order_by(PlatformWebhookEndpointModel.id))
            ).scalars().all()
            return [_endpoint_dict(r) for r in rows]

    async def hq_get_webhook(self, endpoint_id: int) -> dict[str, Any] | None:
        async with self.async_session() as session:
            row = await session.get(PlatformWebhookEndpointModel, endpoint_id)
            return _endpoint_dict(row) if row else None

    async def hq_create_webhook(
        self, *, name: str, url: str, secret: str, events: list[str], enabled: bool, created_by_user_id: int | None
    ) -> dict[str, Any]:
        async with self.async_session() as session:
            endpoint = PlatformWebhookEndpointModel(
                name=name, url=url, secret=secret, events=events, enabled=enabled,
                created_by_user_id=created_by_user_id,
            )
            session.add(endpoint)
            await session.commit()
            await session.refresh(endpoint)
            return _endpoint_dict(endpoint)

    async def hq_update_webhook(self, endpoint_id: int, **values: Any) -> dict[str, Any] | None:
        async with self.async_session() as session:
            endpoint = await session.get(PlatformWebhookEndpointModel, endpoint_id)
            if not endpoint:
                return None
            for key, value in values.items():
                setattr(endpoint, key, value)
            await session.commit()
            await session.refresh(endpoint)
            return _endpoint_dict(endpoint)
