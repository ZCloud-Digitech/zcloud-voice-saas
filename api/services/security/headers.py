"""Security response headers for the API (pure ASGI, so streams and websockets are unaffected)."""

from api.services.security.rate_limit import is_own_proxy

HEADERS = {
    "strict-transport-security": "max-age=31536000; includeSubDomains",
    "x-frame-options": "DENY",
    "x-content-type-options": "nosniff",
    "referrer-policy": "strict-origin-when-cross-origin",
    "permissions-policy": "microphone=(self), camera=(), geolocation=()",
    "content-security-policy": "default-src 'none'; frame-ancestors 'none'; base-uri 'none'",
}
_DOCS = (
    "/docs",
    "/redoc",
    "/api/v1/docs",
    "/api/v1/redoc",
)  # Swagger needs its own scripts


class ForwardedProtoMiddleware:
    """Restore https/wss from a private-network proxy.

    Carriers sign the public https URL, so signature checks need the right scheme even though uvicorn
    no longer trusts every peer. Spoofing the scheme gains nothing without the signing secret.
    """

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] in ("http", "websocket") and is_own_proxy(
            (scope.get("client") or ("",))[0]
        ):
            proto = (
                dict(scope.get("headers") or [])
                .get(b"x-forwarded-proto", b"")
                .decode("latin-1")
            )
            proto = proto.split(",")[-1].strip().lower()
            if proto in ("http", "https"):
                scheme = (
                    proto.replace("http", "ws")
                    if scope["type"] == "websocket"
                    else proto
                )
                scope = {**scope, "scheme": scheme}
        await self.app(scope, receive, send)


class SecurityHeadersMiddleware:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)

        async def with_headers(message):
            if message["type"] == "http.response.start":
                headers = list(message.get("headers") or [])
                present = {k.lower() for k, _ in headers}
                for name, value in HEADERS.items():
                    if name == "content-security-policy" and scope["path"].startswith(
                        _DOCS
                    ):
                        continue
                    if name.encode() not in present:
                        headers.append((name.encode(), value.encode()))
                message = {**message, "headers": headers}
            await send(message)

        await self.app(scope, receive, with_headers)
