"""Rate limiting behind an interface. Default: in-process sliding window (single instance).

Swap in a Redis-backed implementation when running more than one API process.
"""

from __future__ import annotations

import threading
import time
from collections import defaultdict, deque
from dataclasses import dataclass
from typing import Protocol

from fastapi import Request

from app.core.config import get_settings
from app.core.errors import TooManyRequests


@dataclass(frozen=True)
class Limit:
    scope: str
    max_hits: int
    window_seconds: int


class RateLimiter(Protocol):
    def hit(self, limit: Limit, key: str) -> tuple[bool, int]:
        """Record a hit. Returns (allowed, retry_after_seconds)."""
        ...

    def reset(self) -> None: ...


class InMemoryRateLimiter:
    def __init__(self) -> None:
        self._hits: dict[tuple[str, str], deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def hit(self, limit: Limit, key: str) -> tuple[bool, int]:
        now = time.monotonic()
        bucket_key = (limit.scope, key)
        with self._lock:
            bucket = self._hits[bucket_key]
            while bucket and bucket[0] <= now - limit.window_seconds:
                bucket.popleft()
            if len(bucket) >= limit.max_hits:
                retry_after = int(bucket[0] + limit.window_seconds - now) + 1
                return False, retry_after
            bucket.append(now)
            return True, 0

    def reset(self) -> None:
        with self._lock:
            self._hits.clear()


_limiter: RateLimiter = InMemoryRateLimiter()


def get_rate_limiter() -> RateLimiter:
    return _limiter


def client_ip(request: Request) -> str:
    # Behind a reverse proxy, configure uvicorn --proxy-headers / forwarded-allow-ips so
    # request.client reflects the real client; never trust X-Forwarded-For blindly here.
    return request.client.host if request.client else "unknown"


def _scaled(limit: Limit) -> Limit:
    # Local development (and E2E runs against it) gets 10x headroom; test/prod are strict.
    if get_settings().app_env == "dev":
        return Limit(limit.scope, limit.max_hits * 10, limit.window_seconds)
    return limit


def enforce(limit: Limit, key: str) -> None:
    allowed, retry_after = _limiter.hit(_scaled(limit), key)
    if not allowed:
        raise TooManyRequests(headers={"Retry-After": str(retry_after)})


def rate_limit(limit: Limit):  # type: ignore[no-untyped-def]
    """FastAPI dependency factory limiting by client IP."""

    async def _dep(request: Request) -> None:
        enforce(limit, client_ip(request))

    return _dep


# Auth endpoint limits (per IP). Account lockout is enforced separately in the auth service.
LOGIN_LIMIT = Limit("login", 20, 60)
SIGNUP_LIMIT = Limit("signup", 10, 3600)
EMAIL_SEND_LIMIT = Limit("email_send", 5, 3600)
TOKEN_LIMIT = Limit("token", 30, 60)
MFA_LIMIT = Limit("mfa", 10, 300)
