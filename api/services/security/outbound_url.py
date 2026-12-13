"""SSRF guard for client-supplied outbound URLs (webhooks, CRM endpoints). Any port; public IPs only."""

from __future__ import annotations

import ipaddress
import os
from urllib.parse import urlsplit

import httpcore
import httpx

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
        if host.lower() == "localhost" or host.lower().endswith(
            (".local", ".internal", ".localhost")
        ):
            raise SsrfError("Internal hostnames are not allowed")
        try:
            addresses = [
                ipaddress.ip_address(a) for a in await ssrf_deps["resolve"](host)
            ]
        except Exception as exc:  # noqa: BLE001
            raise SsrfError("Could not resolve host") from exc
    if not addresses or not all(_is_public(ip) for ip in addresses):
        raise SsrfError("Address is not public")


class _PinnedBackend(httpcore.AsyncNetworkBackend):
    """Resolve, check and connect in one step, so DNS cannot change between check and connect.
    TLS still verifies the certificate against the hostname."""

    def __init__(self) -> None:
        self._inner = httpcore.AnyIOBackend()

    async def connect_tcp(
        self, host, port, timeout=None, local_address=None, socket_options=None
    ):
        if os.getenv("CLIENT_WEBHOOK_ALLOW_PRIVATE", "false").lower() != "true":
            try:
                addresses = (
                    [host] if _literal(host) else await ssrf_deps["resolve"](host)
                )
            except OSError as exc:
                raise httpcore.ConnectError("Could not resolve host") from exc
            if not addresses or not all(
                _is_public(ipaddress.ip_address(a)) for a in addresses
            ):
                raise httpcore.ConnectError("Address is not public")
            # Not every address of a host is reachable (no IPv6 route, one node down).
            *fallbacks, host = sorted(addresses, key=lambda a: ":" in a)  # IPv4 first
            for address in fallbacks:
                try:
                    return await self._inner.connect_tcp(
                        address, port, timeout, local_address, socket_options
                    )
                except (httpcore.ConnectError, httpcore.ConnectTimeout):
                    continue
        return await self._inner.connect_tcp(
            host, port, timeout, local_address, socket_options
        )

    async def connect_unix_socket(self, path, timeout=None, socket_options=None):
        raise httpcore.ConnectError("Unix sockets are not allowed")

    async def sleep(self, seconds):
        await self._inner.sleep(seconds)


def _literal(host: str) -> bool:
    try:
        ipaddress.ip_address(host)
    except ValueError:
        return False
    return True


def pinned_transport() -> httpx.AsyncHTTPTransport:
    """An httpx transport that only ever connects to the public address it just checked."""
    transport = httpx.AsyncHTTPTransport()
    transport._pool._network_backend = _PinnedBackend()  # httpx exposes no public hook
    return transport
