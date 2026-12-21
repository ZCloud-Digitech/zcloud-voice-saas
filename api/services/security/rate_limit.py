"""Redis sliding-window rate limiting, progressive lockout and body caps, as pure ASGI middleware.

Only the high-risk paths in RULES are touched; everything else (including websockets and streams)
passes straight through.
"""

from __future__ import annotations

import hashlib
import hmac
import ipaddress
import json
import os
import re
import time
import uuid
from dataclasses import dataclass

from loguru import logger

from api.constants import ENVIRONMENT, REDIS_URL

MAX_FAILURES = 5
FAILURE_WINDOW = 900
LOCKOUTS = (60, 300, 900, 3600, 86400)  # progressive: each new lockout is longer
STRIKE_TTL = 86400
FAILURE_STATUSES = {400, 401, 403}
_CGNAT = ipaddress.ip_network("100.64.0.0/10")


def _int(name: str, default: int) -> int:
    return int(os.getenv(name, str(default)))


@dataclass(frozen=True)
class Rule:
    name: str
    path: re.Pattern
    methods: tuple[str, ...] = ("POST",)
    limits: tuple[tuple[int, int], ...] = ()  # (max requests, window seconds)
    max_body: int | None = None
    lockout: bool = False  # count failed responses per IP and per account
    fail_closed: bool = False  # refuse when Redis is down (money at stake)
    by_key: bool = False  # also bucket by Authorization header


def build_rules() -> list[Rule]:
    r = re.compile
    calls = (
        (_int("CALL_LIMIT_PER_MINUTE", 10), 60),
        (_int("CALL_LIMIT_PER_DAY", 500), 86400),
    )
    return [
        Rule(
            "auth",
            r(
                r"^/api/v1/(auth/(login|signup|firebase/session)|hq/auth/login|hq/invites/[^/]+/accept)/?$"
            ),
            limits=((30, 60),),
            max_body=32_000,
            lockout=True,
        ),
        Rule(
            "otp",
            r(r"^/api/v1/(auth|hq/auth)/(phone/.+|.*otp.*)$"),
            limits=((5, 60), (30, 86400)),
            max_body=8_000,
            lockout=True,
        ),
        Rule(
            "outbound",
            r(r"^/api/v1/public/(calls/outbound|agent/.+)$"),
            limits=calls,
            max_body=64_000,
            fail_closed=True,
            by_key=True,
        ),
        Rule(
            "demo-call",
            r(r"^/api/v1/hq/demo/sessions/[^/]+/(call/start|otp|webrtc/offer)$"),
            limits=((5, 60), (_int("DEMO_CALL_LIMIT_PER_DAY", 100), 86400)),
            fail_closed=True,
            by_key=True,
        ),
        Rule(
            "demo",
            r(r"^/api/v1/hq/demo/(?!carrier/).*$"),
            methods=("GET", "POST", "DELETE"),
            limits=((120, 60), (5000, 86400)),
            by_key=True,
        ),
        Rule(
            "demo-request",
            r(r"^/api/v1/public/demo-requests/?$"),
            limits=((5, 60), (20, 86400)),
            max_body=16_000,
        ),
        Rule(
            "webhook",
            r(r"^/api/v1/billing/razorpay/webhook/?$"),
            limits=((300, 60),),
            max_body=256_000,
        ),
        # Carriers send many callbacks from few addresses, so this ceiling is deliberately high.
        Rule(
            "telephony",
            r(r"^/api/v1/telephony/.+$"),
            limits=((1200, 60),),
            max_body=512_000,
        ),
        Rule(
            "embed",
            r(r"^/api/v1/public/embed/.+$"),
            limits=((120, 60),),
            max_body=256_000,
        ),
    ]


def is_own_proxy(peer: str) -> bool:
    """True for peers on a private or platform-internal network."""
    try:
        address = ipaddress.ip_address(peer)
    except ValueError:
        return False
    return address.is_private or address in _CGNAT


def client_ip(scope) -> str:
    """Peer address; X-Forwarded-For is believed only when the peer is our own proxy.

    PaaS edges (Railway among them) connect from 100.64.0.0/10, which ``is_private`` does not cover.
    TRUSTED_PROXY_HOPS says how many proxies append to the header (default 1).
    """
    peer = (scope.get("client") or ("unknown",))[0]
    headers = dict(scope.get("headers") or [])
    # The UI proxy names the real caller and proves itself with a shared secret.
    secret = os.getenv("PROXY_SHARED_SECRET", "")
    if secret and hmac.compare_digest(
        headers.get(b"x-zcv-proxy-secret", b""), secret.encode()
    ):
        proxied = headers.get(b"x-zcv-client-ip", b"").decode("latin-1").strip()
        if proxied:
            return proxied
    forwarded = headers.get(b"x-forwarded-for", b"").decode("latin-1")
    if is_own_proxy(peer) and forwarded:
        chain = [part.strip() for part in forwarded.split(",") if part.strip()]
        if chain:
            return chain[-min(max(_int("TRUSTED_PROXY_HOPS", 1), 1), len(chain))]
    return peer


class Limiter:
    def __init__(self, redis=None, now=time.time):
        self._redis, self.now = redis, now

    async def redis(self):
        if self._redis is None:
            import redis.asyncio as aioredis

            self._redis = aioredis.from_url(
                REDIS_URL, decode_responses=True, socket_timeout=2
            )
        return self._redis

    async def hit(self, key: str, limit: int, window: int) -> int:
        """Record one request. Returns 0 if allowed, else seconds until retry."""
        r, now = await self.redis(), self.now()
        await r.zremrangebyscore(key, 0, now - window)
        if await r.zcard(key) >= limit:
            return window
        await r.zadd(key, {uuid.uuid4().hex: now})
        await r.expire(key, window)
        return 0

    async def locked_for(self, subject: str) -> int:
        ttl = await (await self.redis()).ttl(f"rl:lock:{subject}")
        return max(ttl, 0)

    async def failure(self, subject: str) -> None:
        r = await self.redis()
        if await self.hit(f"rl:fail:{subject}", MAX_FAILURES - 1, FAILURE_WINDOW):
            strikes = await r.incr(f"rl:strike:{subject}")
            await r.expire(f"rl:strike:{subject}", STRIKE_TTL)
            await r.set(
                f"rl:lock:{subject}", "1", ex=LOCKOUTS[min(strikes, len(LOCKOUTS)) - 1]
            )
            await r.delete(f"rl:fail:{subject}")

    async def success(self, subject: str) -> None:
        await (await self.redis()).delete(f"rl:fail:{subject}")


async def _reply(
    send, status: int, detail: str, retry_after: int | None = None
) -> None:
    body = json.dumps({"detail": detail}).encode()
    headers = [
        (b"content-type", b"application/json"),
        (b"content-length", str(len(body)).encode()),
    ]
    if retry_after:
        headers.append((b"retry-after", str(retry_after).encode()))
    await send({"type": "http.response.start", "status": status, "headers": headers})
    await send({"type": "http.response.body", "body": body})


def _account(body: bytes) -> str | None:
    try:
        data = json.loads(body)
        value = data.get("email") or data.get("phone") or data.get("phone_number")
    except (ValueError, AttributeError):
        return None
    return (
        hashlib.sha256(str(value).strip().lower().encode()).hexdigest()[:24]
        if value
        else None
    )


class RateLimitMiddleware:
    def __init__(
        self,
        app,
        limiter: Limiter | None = None,
        rules: list[Rule] | None = None,
        enabled: bool | None = None,
    ):
        self.app = app
        self.limiter = limiter or Limiter()
        self.rules = rules if rules is not None else build_rules()
        default = "false" if ENVIRONMENT == "test" else "true"
        self.enabled = (
            os.getenv("RATE_LIMIT_ENABLED", default).lower() == "true"
            if enabled is None
            else enabled
        )

    async def __call__(self, scope, receive, send):
        rule = None
        if self.enabled and scope["type"] == "http":
            rule = next(
                (
                    x
                    for x in self.rules
                    if scope["method"] in x.methods and x.path.match(scope["path"])
                ),
                None,
            )
        if rule is None:
            return await self.app(scope, receive, send)

        body = b""
        if rule.max_body is not None:
            more = True
            while more:
                message = await receive()
                if message["type"] != "http.request":
                    break
                body += message.get("body", b"")
                more = message.get("more_body", False)
                if len(body) > rule.max_body:
                    return await _reply(send, 413, "Request body is too large")
            replayed = False
            original = receive

            async def receive():  # noqa: F811 - hand the buffered body to the app
                nonlocal replayed
                if not replayed:
                    replayed = True
                    return {"type": "http.request", "body": body, "more_body": False}
                return await original()

        ip = client_ip(scope)
        subjects = [f"{rule.name}:ip:{ip}"]
        headers = dict(scope.get("headers") or [])
        if rule.by_key and headers.get(b"authorization"):
            subjects.append(
                f"{rule.name}:key:{hashlib.sha256(headers[b'authorization']).hexdigest()[:24]}"
            )
        account = _account(body) if rule.lockout else None
        if account:
            subjects.append(f"{rule.name}:acct:{account}")
        try:
            if rule.lockout:
                for subject in subjects:
                    wait = await self.limiter.locked_for(subject)
                    if wait:
                        return await _reply(
                            send,
                            429,
                            "Too many failed attempts. Try again later.",
                            wait,
                        )
            for subject in subjects:
                for limit, window in rule.limits:
                    wait = await self.limiter.hit(
                        f"rl:{subject}:{window}", limit, window
                    )
                    if wait:
                        return await _reply(
                            send,
                            429,
                            "Too many requests. Please try again later.",
                            wait,
                        )
        except Exception:  # noqa: BLE001
            logger.warning("Rate limiter unavailable for {}", rule.name)
            if rule.fail_closed:
                return await _reply(send, 503, "Service temporarily unavailable")
            return await self.app(scope, receive, send)

        status = 500

        async def capture(message):
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
                if rule.lockout:  # record before the client sees the answer
                    try:
                        for subject in subjects:
                            if status in FAILURE_STATUSES:
                                await self.limiter.failure(subject)
                            elif (
                                status < 300
                                and ":acct:" in subject
                                and not scope["path"].endswith("request-otp")
                            ):
                                await self.limiter.success(subject)
                    except Exception:  # noqa: BLE001
                        logger.warning("Could not record auth attempt")
            await send(message)

        await self.app(scope, receive, capture)
