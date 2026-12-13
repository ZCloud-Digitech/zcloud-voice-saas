"""Capability token for call-transfer callbacks.

The carrier calls back exactly the URL we hand it, so an HMAC of the transfer id in that URL proves
the request comes from someone we gave it to. This works for every provider, signed or not.
"""

from __future__ import annotations

import hashlib
import hmac

from fastapi import HTTPException, Request

from api import constants

_DEFAULT_JWT_SECRET = "change-me-in-production"


def _secret() -> bytes:
    """First real server secret available; all of them are shared by every worker."""
    jwt = constants.OSS_JWT_SECRET
    secret = (
        constants.TELEPHONY_WS_TOKEN_SECRET
        or (jwt if jwt != _DEFAULT_JWT_SECRET else None)
        or constants.DATABASE_URL
    )
    return secret.encode()


def transfer_token(transfer_id: str) -> str:
    return hmac.new(
        _secret(), b"transfer-callback:" + transfer_id.encode(), hashlib.sha256
    ).hexdigest()


def signed_transfer_url(url: str, transfer_id: str) -> str:
    return f"{url}?token={transfer_token(transfer_id)}"


async def require_transfer_token(transfer_id: str, request: Request) -> None:
    """Route dependency: reject a callback whose token does not match its transfer id."""
    presented = request.query_params.get("token", "")
    if not hmac.compare_digest(
        presented.encode(), transfer_token(transfer_id).encode()
    ):
        raise HTTPException(status_code=403, detail="Invalid transfer callback token")
