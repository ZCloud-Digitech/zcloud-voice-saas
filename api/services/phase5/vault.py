"""AES-256-GCM encryption for stored CRM/ERP credentials. Key: ``VAULT_ENCRYPTION_KEY`` (32 bytes, base64 or hex)."""

from __future__ import annotations

import base64
import binascii
import json
import os
from typing import Any

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from api import constants

_PREFIX = "v1:"


class VaultError(Exception):
    pass


def _key() -> bytes:
    raw = (constants.VAULT_ENCRYPTION_KEY or "").strip()
    if not raw:
        raise VaultError("VAULT_ENCRYPTION_KEY is not set")
    for decode in (lambda s: bytes.fromhex(s), lambda s: base64.b64decode(s, validate=True)):
        try:
            key = decode(raw)
        except (ValueError, binascii.Error):
            continue
        if len(key) == 32:
            return key
    raise VaultError("VAULT_ENCRYPTION_KEY must decode to exactly 32 bytes")


def is_configured() -> bool:
    try:
        _key()
        return True
    except VaultError:
        return False


def encrypt(data: dict[str, Any]) -> str:
    nonce = os.urandom(12)
    ct = AESGCM(_key()).encrypt(nonce, json.dumps(data).encode(), None)
    return _PREFIX + base64.b64encode(nonce + ct).decode()


def decrypt(token: str) -> dict[str, Any]:
    if not token.startswith(_PREFIX):
        raise VaultError("Unknown ciphertext format")
    blob = base64.b64decode(token[len(_PREFIX):])
    try:
        return json.loads(AESGCM(_key()).decrypt(blob[:12], blob[12:], None))
    except Exception as exc:  # wrong key or tampered data
        raise VaultError("Could not decrypt credentials") from exc
