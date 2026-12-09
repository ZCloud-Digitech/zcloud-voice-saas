"""Persistence for tenant Z Cloud managed keys (``zc_live_...``). Only the hash and a short
prefix are stored; the plain key exists once, at issue time."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from sqlalchemy import and_, select, update

from api.db.base_client import BaseDBClient
from api.db.models import APIKeyModel
from api.utils.api_key import ZCLOUD_KEY_NAME, generate_zcloud_key, hash_api_key


def _row(k: APIKeyModel) -> dict[str, Any]:
    return {
        "id": k.id, "organization_id": k.organization_id, "key_prefix": k.key_prefix,
        "created_at": k.created_at, "last_used_at": k.last_used_at, "is_active": k.is_active,
    }


class ZCloudKeyClient(BaseDBClient):
    async def zcloud_key_get_active(self, organization_id: int) -> dict[str, Any] | None:
        async with self.async_session() as session:
            k = (
                await session.execute(
                    select(APIKeyModel)
                    .where(
                        and_(
                            APIKeyModel.organization_id == organization_id,
                            APIKeyModel.name == ZCLOUD_KEY_NAME,
                            APIKeyModel.is_active.is_(True),
                            APIKeyModel.archived_at.is_(None),
                        )
                    )
                    .order_by(APIKeyModel.id.desc())
                    .limit(1)
                )
            ).scalars().first()
            return _row(k) if k else None

    async def zcloud_key_issue(self, organization_id: int, *, rotate: bool = False) -> tuple[dict[str, Any], str] | None:
        """Issue a key. Returns (row, plain_key), or None when one is active and rotate is False."""
        existing = await self.zcloud_key_get_active(organization_id)
        if existing and not rotate:
            return None
        raw, key_hash, prefix = generate_zcloud_key()
        async with self.async_session() as session:
            if existing:
                await session.execute(
                    update(APIKeyModel)
                    .where(and_(APIKeyModel.organization_id == organization_id, APIKeyModel.name == ZCLOUD_KEY_NAME))
                    .values(is_active=False, archived_at=datetime.now(UTC))
                )
            k = APIKeyModel(
                organization_id=organization_id, name=ZCLOUD_KEY_NAME, key_hash=key_hash,
                key_prefix=prefix, is_active=True,
            )
            session.add(k)
            await session.commit()
            await session.refresh(k)
            return _row(k), raw

    async def zcloud_key_lookup(self, raw_key: str) -> dict[str, Any] | None:
        async with self.async_session() as session:
            k = (
                await session.execute(
                    select(APIKeyModel).where(
                        and_(
                            APIKeyModel.key_hash == hash_api_key(raw_key),
                            APIKeyModel.name == ZCLOUD_KEY_NAME,
                            APIKeyModel.is_active.is_(True),
                            APIKeyModel.archived_at.is_(None),
                        )
                    )
                )
            ).scalars().first()
            if not k:
                return None
            await session.execute(update(APIKeyModel).where(APIKeyModel.id == k.id).values(last_used_at=datetime.now(UTC)))
            await session.commit()
            return _row(k)
