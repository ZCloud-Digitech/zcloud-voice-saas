import hashlib
import secrets
from typing import Tuple


def generate_api_key() -> Tuple[str, str, str]:
    """Generate a new API key with its hash and prefix.

    Returns:
        Tuple of (raw_api_key, key_hash, key_prefix)
        - raw_api_key: The actual API key to give to the user
        - key_hash: SHA256 hash of the key for storage
        - key_prefix: First 8 characters for display purposes
    """
    raw_api_key = f"dgr_{secrets.token_urlsafe(32)}"
    key_hash = hashlib.sha256(raw_api_key.encode()).hexdigest()
    key_prefix = raw_api_key[:8]

    return raw_api_key, key_hash, key_prefix


def hash_api_key(raw_api_key: str) -> str:
    """Hash an API key for comparison.

    Args:
        raw_api_key: The raw API key to hash

    Returns:
        SHA256 hash of the API key
    """
    return hashlib.sha256(raw_api_key.encode()).hexdigest()


ZCLOUD_KEY_PREFIX = "zc_live_"
ZCLOUD_KEY_NAME = "zcloud-managed"


def generate_zcloud_key() -> Tuple[str, str, str]:
    """Return (raw_key, sha256_hash, display_prefix) for a tenant ``zc_live_`` key."""
    raw = f"{ZCLOUD_KEY_PREFIX}{secrets.token_urlsafe(32)}"
    return raw, hashlib.sha256(raw.encode()).hexdigest(), raw[: len(ZCLOUD_KEY_PREFIX) + 4]


def is_zcloud_key(value: str | None) -> bool:
    return bool(value) and value.startswith(ZCLOUD_KEY_PREFIX) and len(value) > len(ZCLOUD_KEY_PREFIX) + 16
