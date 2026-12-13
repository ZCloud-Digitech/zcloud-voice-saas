"""SSRF guard for client-supplied outbound URLs (webhooks, CRM endpoints). Any port; public IPs only."""

from __future__ import annotations

import ipaddress
import os
from urllib.parse import urlsplit

from api.hq.demo.ssrf import SsrfError, _is_public, ssrf_deps


async def assert_public_destination(url: str) -> None:
    """Resolve the host now and refuse private, loopback, link-local or metadata addresses."""
    parts = urlsplit((url or "").strip())
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise SsrfError("A valid http(s) URL is required")
    if os.getenv("CLIENT_WEBHOOK_ALLOW_PRIVATE", "false").lower() == "true":
        return
    host = parts.hostname
    try:
        addresses = [ipaddress.ip_address(host)]
    except ValueError:
        if host.lower() == "localhost" or host.lower().endswith((".local", ".internal", ".localhost")):
            raise SsrfError("Internal hostnames are not allowed")
        try:
            addresses = [ipaddress.ip_address(a) for a in await ssrf_deps["resolve"](host)]
        except Exception as exc:  # noqa: BLE001
            raise SsrfError("Could not resolve host") from exc
    if not addresses or not all(_is_public(ip) for ip in addresses):
        raise SsrfError("Address is not public")
