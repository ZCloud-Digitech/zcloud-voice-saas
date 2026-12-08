"""Redis-only ephemeral demo state. Nothing here is ever written to PostgreSQL.

Every key lives under ``demo:{session_id}:`` with a hard 15-minute TTL and is deleted explicitly
when the session ends.
"""

from __future__ import annotations

import json
import re
import secrets
from typing import Any

SESSION_TTL_SECONDS = 15 * 60
_WORD = re.compile(r"[\w஀-௿]+", re.UNICODE)
_STOP = {"the", "a", "an", "is", "are", "of", "to", "and", "or", "in", "on", "for", "do", "you", "your", "what", "how", "can", "i"}

_client = None


def get_redis():
    global _client
    if _client is None:
        from redis.asyncio import from_url

        from api import constants

        _client = from_url(constants.REDIS_URL, decode_responses=True)
    return _client


def _k(session_id: str, name: str) -> str:
    return f"demo:{session_id}:{name}"


def tokens(text: str) -> set[str]:
    return {w.lower() for w in _WORD.findall(text) if len(w) > 2 and w.lower() not in _STOP}


class DemoStore:
    def __init__(self, redis=None):
        self.redis = redis or get_redis()

    async def create_session(self, *, persona: str, gender: str, language: str = "en") -> str:
        sid = secrets.token_urlsafe(16)
        await self.redis.set(
            _k(sid, "meta"),
            json.dumps({"persona": persona, "gender": gender, "language": language, "grounded": False}),
            ex=SESSION_TTL_SECONDS,
        )
        return sid

    async def get_meta(self, session_id: str) -> dict[str, Any] | None:
        raw = await self.redis.get(_k(session_id, "meta"))
        return json.loads(raw) if raw else None

    async def save_knowledge(self, session_id: str, chunks: list[str]) -> int:
        meta = await self.get_meta(session_id)
        if meta is None:
            raise KeyError("session expired")
        await self.redis.set(_k(session_id, "chunks"), json.dumps(chunks), ex=SESSION_TTL_SECONDS)
        meta["grounded"] = bool(chunks)
        meta["chunk_count"] = len(chunks)
        await self.redis.set(_k(session_id, "meta"), json.dumps(meta), ex=SESSION_TTL_SECONDS)
        return len(chunks)

    async def chunks(self, session_id: str) -> list[str]:
        raw = await self.redis.get(_k(session_id, "chunks"))
        return json.loads(raw) if raw else []

    async def retrieve(self, session_id: str, query: str, k: int = 4) -> list[str]:
        """Top-k chunks by keyword overlap; empty when nothing relevant (so the agent declines)."""
        q = tokens(query)
        if not q:
            return []
        scored = []
        for chunk in await self.chunks(session_id):
            overlap = len(q & tokens(chunk))
            if overlap:
                scored.append((overlap, chunk))
        scored.sort(key=lambda item: -item[0])
        return [c for _, c in scored[:k]]

    async def set_phone(self, session_id: str, phone: str) -> None:
        await self.redis.set(_k(session_id, "phone"), phone, ex=SESSION_TTL_SECONDS)

    async def get_phone(self, session_id: str) -> str | None:
        return await self.redis.get(_k(session_id, "phone"))

    async def set_telemetry(self, session_id: str, data: dict[str, Any]) -> None:
        await self.redis.set(_k(session_id, "tele"), json.dumps(data), ex=SESSION_TTL_SECONDS)

    async def get_telemetry(self, session_id: str) -> dict[str, Any] | None:
        raw = await self.redis.get(_k(session_id, "tele"))
        return json.loads(raw) if raw else None

    async def purge(self, session_id: str) -> int:
        """Delete every key of the session (knowledge, phone, OTP, gates, telemetry)."""
        deleted = 0
        async for key in self.redis.scan_iter(match=f"demo:{session_id}:*"):
            deleted += await self.redis.delete(key)
        return deleted
