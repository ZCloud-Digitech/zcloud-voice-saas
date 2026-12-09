"""Persistence for the Phase 5 developer portal, CRM/ERP vault and human escalations.
All SQLAlchemy access for these features lives here."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from sqlalchemy import and_, select, update

from api.db.base_client import BaseDBClient
from api.db.models import (
    ClientApiKeyModel,
    CrmIntegrationModel,
    HumanEscalationModel,
    OrgWebhookEndpointModel,
)


def _key_row(k: ClientApiKeyModel) -> dict[str, Any]:
    return {"id": k.id, "organization_id": k.organization_id, "name": k.name, "key_prefix": k.key_prefix,
            "scopes": list(k.scopes or []), "created_by": k.created_by, "created_at": k.created_at,
            "last_used_at": k.last_used_at, "revoked_at": k.revoked_at}


def _crm_row(c: CrmIntegrationModel, *, with_secret: bool = False) -> dict[str, Any]:
    row = {"id": c.id, "organization_id": c.organization_id, "provider": c.provider, "name": c.name,
           "endpoint_url": c.endpoint_url, "field_mapping": c.field_mapping or {},
           "sync_on_outcomes": list(c.sync_on_outcomes or []), "is_active": c.is_active,
           "last_synced_at": c.last_synced_at, "last_error": c.last_error, "created_at": c.created_at}
    if with_secret:
        row["encrypted_credentials"] = c.encrypted_credentials
    return row


def _hook_row(w: OrgWebhookEndpointModel, *, with_secret: bool = False) -> dict[str, Any]:
    row = {"id": w.id, "url": w.url, "events": list(w.events or []), "is_active": w.is_active,
           "created_at": w.created_at}
    if with_secret:
        row["secret"] = w.secret
    return row


def _esc_row(e: HumanEscalationModel) -> dict[str, Any]:
    return {"id": e.id, "workflow_run_id": e.workflow_run_id, "trigger": e.trigger, "brief": e.brief or {},
            "delivery": e.delivery or {}, "acknowledged_at": e.acknowledged_at, "created_at": e.created_at}


class DeveloperClient(BaseDBClient):
    # ---- scoped public API keys ----
    async def client_key_create(self, organization_id: int, name: str, scopes: list[str],
                                key_hash: str, key_prefix: str, created_by: int | None) -> dict[str, Any]:
        async with self.async_session() as session:
            k = ClientApiKeyModel(organization_id=organization_id, name=name, scopes=scopes,
                                  key_hash=key_hash, key_prefix=key_prefix, created_by=created_by)
            session.add(k)
            await session.commit()
            await session.refresh(k)
            return _key_row(k)

    async def client_key_list(self, organization_id: int) -> list[dict[str, Any]]:
        async with self.async_session() as session:
            rows = (await session.execute(
                select(ClientApiKeyModel).where(and_(ClientApiKeyModel.organization_id == organization_id,
                                                     ClientApiKeyModel.revoked_at.is_(None)))
                .order_by(ClientApiKeyModel.id.desc()))).scalars().all()
            return [_key_row(k) for k in rows]

    async def client_key_revoke(self, organization_id: int, key_id: int) -> bool:
        async with self.async_session() as session:
            res = await session.execute(
                update(ClientApiKeyModel)
                .where(and_(ClientApiKeyModel.id == key_id, ClientApiKeyModel.organization_id == organization_id,
                            ClientApiKeyModel.revoked_at.is_(None)))
                .values(revoked_at=datetime.now(UTC)))
            await session.commit()
            return (res.rowcount or 0) > 0

    async def client_key_validate(self, key_hash: str) -> dict[str, Any] | None:
        async with self.async_session() as session:
            k = (await session.execute(select(ClientApiKeyModel).where(and_(
                ClientApiKeyModel.key_hash == key_hash, ClientApiKeyModel.revoked_at.is_(None))))).scalars().first()
            if not k:
                return None
            k.last_used_at = datetime.now(UTC)
            await session.commit()
            return _key_row(k)

    # ---- outbound webhooks ----
    async def webhook_endpoint_create(self, organization_id: int, url: str, events: list[str], secret: str) -> dict[str, Any]:
        async with self.async_session() as session:
            w = OrgWebhookEndpointModel(organization_id=organization_id, url=url, events=events, secret=secret)
            session.add(w)
            await session.commit()
            await session.refresh(w)
            return _hook_row(w, with_secret=True)

    async def webhook_endpoint_list(self, organization_id: int, *, event: str | None = None,
                                    with_secret: bool = False) -> list[dict[str, Any]]:
        async with self.async_session() as session:
            rows = (await session.execute(select(OrgWebhookEndpointModel).where(and_(
                OrgWebhookEndpointModel.organization_id == organization_id,
                OrgWebhookEndpointModel.is_active.is_(True))).order_by(OrgWebhookEndpointModel.id))).scalars().all()
            return [_hook_row(w, with_secret=with_secret) for w in rows if event is None or event in (w.events or [])]

    async def webhook_endpoint_delete(self, organization_id: int, endpoint_id: int) -> bool:
        async with self.async_session() as session:
            res = await session.execute(update(OrgWebhookEndpointModel).where(and_(
                OrgWebhookEndpointModel.id == endpoint_id, OrgWebhookEndpointModel.organization_id == organization_id,
                OrgWebhookEndpointModel.is_active.is_(True))).values(is_active=False))
            await session.commit()
            return (res.rowcount or 0) > 0

    # ---- CRM / ERP vault ----
    async def crm_create(self, organization_id: int, *, provider: str, name: str, endpoint_url: str | None,
                         encrypted_credentials: str, field_mapping: dict, sync_on_outcomes: list[str]) -> dict[str, Any]:
        async with self.async_session() as session:
            c = CrmIntegrationModel(organization_id=organization_id, provider=provider, name=name,
                                    endpoint_url=endpoint_url, encrypted_credentials=encrypted_credentials,
                                    field_mapping=field_mapping, sync_on_outcomes=sync_on_outcomes)
            session.add(c)
            await session.commit()
            await session.refresh(c)
            return _crm_row(c)

    async def crm_list(self, organization_id: int, *, with_secret: bool = False,
                       only_active: bool = False) -> list[dict[str, Any]]:
        async with self.async_session() as session:
            q = select(CrmIntegrationModel).where(CrmIntegrationModel.organization_id == organization_id)
            if only_active:
                q = q.where(CrmIntegrationModel.is_active.is_(True))
            rows = (await session.execute(q.order_by(CrmIntegrationModel.id))).scalars().all()
            return [_crm_row(c, with_secret=with_secret) for c in rows]

    async def crm_delete(self, organization_id: int, crm_id: int) -> bool:
        async with self.async_session() as session:
            c = (await session.execute(select(CrmIntegrationModel).where(and_(
                CrmIntegrationModel.id == crm_id, CrmIntegrationModel.organization_id == organization_id)))).scalars().first()
            if not c:
                return False
            await session.delete(c)
            await session.commit()
            return True

    async def crm_record_sync(self, crm_id: int, error: str | None) -> None:
        async with self.async_session() as session:
            await session.execute(update(CrmIntegrationModel).where(CrmIntegrationModel.id == crm_id).values(
                last_synced_at=datetime.now(UTC), last_error=error))
            await session.commit()

    # ---- human escalations ----
    async def escalation_create(self, organization_id: int, *, workflow_run_id: int | None, trigger: str,
                                brief: dict, delivery: dict) -> dict[str, Any]:
        async with self.async_session() as session:
            e = HumanEscalationModel(organization_id=organization_id, workflow_run_id=workflow_run_id,
                                     trigger=trigger, brief=brief, delivery=delivery)
            session.add(e)
            await session.commit()
            await session.refresh(e)
            return _esc_row(e)

    async def escalation_list(self, organization_id: int, limit: int = 50) -> list[dict[str, Any]]:
        async with self.async_session() as session:
            rows = (await session.execute(select(HumanEscalationModel).where(
                HumanEscalationModel.organization_id == organization_id)
                .order_by(HumanEscalationModel.id.desc()).limit(limit))).scalars().all()
            return [_esc_row(e) for e in rows]

    async def escalation_acknowledge(self, organization_id: int, escalation_id: int) -> bool:
        async with self.async_session() as session:
            res = await session.execute(update(HumanEscalationModel).where(and_(
                HumanEscalationModel.id == escalation_id, HumanEscalationModel.organization_id == organization_id))
                .values(acknowledged_at=datetime.now(UTC)))
            await session.commit()
            return (res.rowcount or 0) > 0
