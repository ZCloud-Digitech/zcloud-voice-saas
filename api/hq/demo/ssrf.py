"""SSRF-safe page fetching for the demo scraper.

Every hop (including redirects) is validated: http/https only, no credentials in the URL, only
ports 80/443, and every address the host resolves to must be public. Responses are size- and
time-capped and must be text/html or plain text.
"""

from __future__ import annotations

import asyncio
import ipaddress
import socket
from typing import Awaitable, Callable
from urllib.parse import urljoin, urlsplit

import httpx

MAX_BYTES = 1_500_000
MAX_REDIRECTS = 3
TIMEOUT_SECONDS = 8
ALLOWED_PORTS = {None, 80, 443}


class SsrfError(ValueError):
    """The URL is not allowed to be fetched."""


def _is_public(ip: ipaddress._BaseAddress) -> bool:
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped:
        ip = ip.ipv4_mapped
    return not (
        ip.is_private
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_multicast
        or ip.is_reserved
        or ip.is_unspecified
        or (
            isinstance(ip, ipaddress.IPv4Address)
            and ip in ipaddress.ip_network("100.64.0.0/10")
        )
    )


async def _system_resolve(host: str) -> list[str]:
    loop = asyncio.get_running_loop()
    infos = await loop.getaddrinfo(host, None, type=socket.SOCK_STREAM)
    return sorted({info[4][0] for info in infos})


# Injectable for tests.
ssrf_deps: dict[str, Callable[..., Awaitable]] = {"resolve": _system_resolve}


async def validate_public_url(url: str) -> str:
    """Returns the normalised URL or raises SsrfError."""
    parts = urlsplit((url or "").strip())
    if parts.scheme not in ("http", "https"):
        raise SsrfError("Only http and https URLs are allowed")
    if parts.username or parts.password:
        raise SsrfError("URLs with credentials are not allowed")
    host = parts.hostname
    if not host:
        raise SsrfError("URL has no host")
    try:
        port = parts.port
    except ValueError as exc:
        raise SsrfError("Invalid port") from exc
    if port not in ALLOWED_PORTS:
        raise SsrfError("Only ports 80 and 443 are allowed")
    try:
        literal = [ipaddress.ip_address(host)]
    except ValueError:
        literal = None
    if literal is None:
        if host.lower() in ("localhost",) or host.lower().endswith(
            (".local", ".internal", ".localhost")
        ):
            raise SsrfError("Internal hostnames are not allowed")
        try:
            addresses = await ssrf_deps["resolve"](host)
        except Exception as exc:  # noqa: BLE001
            raise SsrfError("Could not resolve host") from exc
        literal = [ipaddress.ip_address(a) for a in addresses]
    if not literal or not all(_is_public(ip) for ip in literal):
        raise SsrfError("Address is not public")
    return parts.geturl()


async def _http_get(url: str) -> tuple[int, dict[str, str], bytes]:
    from api.services.security.outbound_url import (
        pinned_transport,  # imports from this module
    )

    async with httpx.AsyncClient(
        timeout=TIMEOUT_SECONDS, follow_redirects=False, transport=pinned_transport()
    ) as client:
        async with client.stream(
            "GET", url, headers={"User-Agent": "ZCloudDemoBot/1.0"}
        ) as resp:
            body = b""
            async for chunk in resp.aiter_bytes():
                body += chunk
                if len(body) > MAX_BYTES:
                    raise SsrfError("Page is too large")
            return (
                resp.status_code,
                {k.lower(): v for k, v in resp.headers.items()},
                body,
            )


ssrf_deps["get"] = _http_get


async def safe_fetch(url: str) -> tuple[str, str]:
    """Fetch ``url`` following at most MAX_REDIRECTS validated redirects. Returns (final_url, html)."""
    current = await validate_public_url(url)
    for _ in range(MAX_REDIRECTS + 1):
        status, headers, body = await ssrf_deps["get"](current)
        if status in (301, 302, 303, 307, 308):
            location = headers.get("location")
            if not location:
                raise SsrfError("Redirect without location")
            current = await validate_public_url(urljoin(current, location))
            continue
        if status >= 400:
            raise SsrfError(f"Page returned HTTP {status}")
        ctype = headers.get("content-type", "text/html").split(";")[0].strip().lower()
        if ctype not in ("text/html", "text/plain", "application/xhtml+xml"):
            raise SsrfError("Unsupported content type")
        return current, body.decode("utf-8", errors="replace")
    raise SsrfError("Too many redirects")
