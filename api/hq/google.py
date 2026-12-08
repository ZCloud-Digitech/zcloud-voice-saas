"""Google OAuth 2.0 (authorization code + PKCE + signed state) for HQ sign-in.

Only HQ uses it: a verified Google address must belong to an ACTIVE platform admin, or
match a pending partner invite carried in the state. It never creates customer accounts.
"""

from __future__ import annotations

import base64
import hashlib
import secrets
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import urlencode

import aiohttp
import jwt

from api import constants


def configured() -> bool:
    return bool(constants.GOOGLE_CLIENT_ID and constants.GOOGLE_CLIENT_SECRET)


def redirect_uri() -> str:
    if constants.GOOGLE_REDIRECT_URI:
        return constants.GOOGLE_REDIRECT_URI
    return f"{constants.BACKEND_API_ENDPOINT.rstrip('/')}/api/v1/hq/auth/google/callback"


def _pkce_challenge(verifier: str) -> str:
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")


def new_state(invite_token: str | None = None) -> tuple[str, str]:
    """Returns (signed state token, pkce challenge). The state carries the verifier."""
    verifier = secrets.token_urlsafe(48)
    payload = {
        "n": secrets.token_urlsafe(16),
        "v": verifier,
        "inv": invite_token,
        "exp": datetime.now(UTC) + timedelta(minutes=10),
        "aud": "hq-google",
    }
    token = jwt.encode(payload, constants.OSS_JWT_SECRET, algorithm="HS256")
    return token, _pkce_challenge(verifier)


def read_state(token: str | None) -> dict[str, Any] | None:
    if not token:
        return None
    try:
        return jwt.decode(
            token, constants.OSS_JWT_SECRET, algorithms=["HS256"], audience="hq-google"
        )
    except jwt.PyJWTError:
        return None


def authorization_url(state: str, challenge: str) -> str:
    return "https://accounts.google.com/o/oauth2/v2/auth?" + urlencode(
        {
            "client_id": constants.GOOGLE_CLIENT_ID,
            "redirect_uri": redirect_uri(),
            "response_type": "code",
            "scope": "openid email profile",
            "state": state,
            "code_challenge": challenge,
            "code_challenge_method": "S256",
            "prompt": "select_account",
        }
    )


async def _exchange(code: str, verifier: str) -> str:
    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=10)) as s:
        async with s.post(
            "https://oauth2.googleapis.com/token",
            data={
                "code": code,
                "code_verifier": verifier,
                "client_id": constants.GOOGLE_CLIENT_ID,
                "client_secret": constants.GOOGLE_CLIENT_SECRET,
                "redirect_uri": redirect_uri(),
                "grant_type": "authorization_code",
            },
        ) as resp:
            body = await resp.json(content_type=None)
            if resp.status != 200 or "access_token" not in body:
                raise RuntimeError(f"Google token exchange failed ({resp.status})")
            return body["access_token"]


async def _userinfo(access_token: str) -> dict[str, Any]:
    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=10)) as s:
        async with s.get(
            "https://openidconnect.googleapis.com/v1/userinfo",
            headers={"Authorization": f"Bearer {access_token}"},
        ) as resp:
            body = await resp.json(content_type=None)
            if resp.status != 200 or not body.get("email"):
                raise RuntimeError(f"Google userinfo failed ({resp.status})")
            return body


async def fetch_profile(code: str, verifier: str) -> dict[str, Any]:
    access = await google_deps["exchange"](code, verifier)
    info = await google_deps["userinfo"](access)
    return {
        "sub": str(info.get("sub", "")),
        "email": str(info["email"]).lower(),
        "email_verified": info.get("email_verified") in (True, "true"),
        "name": info.get("name"),
    }


# Injectable for tests (no network).
google_deps = {"exchange": _exchange, "userinfo": _userinfo}
