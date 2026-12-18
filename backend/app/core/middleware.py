"""HTTP middleware: request IDs + access logging, security headers, CSRF protection."""

from __future__ import annotations

import hashlib
import hmac
import secrets
import time
import uuid
from collections.abc import Awaitable, Callable
from urllib.parse import urlsplit

import structlog
from fastapi import FastAPI, Request, Response
from fastapi.responses import JSONResponse

from app.core.config import Settings

log = structlog.get_logger("http")

CSRF_COOKIE = "cb_csrf"
CSRF_HEADER = "x-csrf-token"
_UNSAFE_METHODS = {"POST", "PUT", "PATCH", "DELETE"}

CallNext = Callable[[Request], Awaitable[Response]]


# ---------- CSRF (signed double-submit cookie + Origin check) ----------


def _csrf_sig(settings: Settings, nonce: str) -> str:
    key = settings.jwt_secret.get_secret_value().encode()
    return hmac.new(key, f"csrf:{nonce}".encode(), hashlib.sha256).hexdigest()[:32]


def new_csrf_token(settings: Settings) -> str:
    nonce = secrets.token_urlsafe(24)
    return f"{nonce}.{_csrf_sig(settings, nonce)}"


def csrf_token_valid(settings: Settings, token: str | None) -> bool:
    if not token or "." not in token:
        return False
    nonce, sig = token.rsplit(".", 1)
    return hmac.compare_digest(sig, _csrf_sig(settings, nonce))


def set_csrf_cookie(response: Response, settings: Settings, token: str) -> None:
    response.set_cookie(
        CSRF_COOKIE,
        token,
        max_age=60 * 60 * 24 * 30,
        path="/",
        secure=settings.cookie_secure,
        httponly=False,  # must be readable by the SPA to echo in the header
        samesite="lax",
    )


def _origin_allowed(request: Request, settings: Settings) -> bool:
    origin = request.headers.get("origin")
    if origin is None:
        referer = request.headers.get("referer")
        if referer is None:
            # Non-browser clients (curl, tests) send neither; the token check still applies.
            return True
        parts = urlsplit(referer)
        origin = f"{parts.scheme}://{parts.netloc}"
    allowed = {o.rstrip("/") for o in settings.cors_origins}
    allowed.add(settings.app_base_url.rstrip("/"))
    # Same-origin requests (API served from the same host as the request) are fine too.
    allowed.add(f"{request.url.scheme}://{request.url.netloc}")
    return origin.rstrip("/") in allowed


def install_middleware(
    app: FastAPI, settings: Settings, csrf_exempt_prefixes: tuple[str, ...]
) -> None:
    @app.middleware("http")
    async def csrf_protect(request: Request, call_next: CallNext) -> Response:
        path = request.url.path
        if (
            request.method in _UNSAFE_METHODS
            and path.startswith(settings.api_prefix)
            and not path.startswith(csrf_exempt_prefixes)
        ):
            cookie = request.cookies.get(CSRF_COOKIE)
            header = request.headers.get(CSRF_HEADER)
            if (
                not _origin_allowed(request, settings)
                or not cookie
                or not header
                or not hmac.compare_digest(cookie, header)
                or not csrf_token_valid(settings, cookie)
            ):
                return JSONResponse(
                    {
                        "error": {
                            "code": "csrf_failed",
                            "message": "Your session security token is missing or invalid. "
                            "Refresh the page and try again.",
                            "details": None,
                        }
                    },
                    status_code=403,
                )
        response = await call_next(request)
        already_set = any(
            v.startswith(f"{CSRF_COOKIE}=") for v in response.headers.getlist("set-cookie")
        )
        if (
            CSRF_COOKIE not in request.cookies
            and not already_set
            and path.startswith(settings.api_prefix)
        ):
            set_csrf_cookie(response, settings, new_csrf_token(settings))
        return response

    @app.middleware("http")
    async def security_headers(request: Request, call_next: CallNext) -> Response:
        response = await call_next(request)
        h = response.headers
        h.setdefault("X-Content-Type-Options", "nosniff")
        h.setdefault("X-Frame-Options", "DENY")
        h.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        h.setdefault("Cross-Origin-Opener-Policy", "same-origin")
        h.setdefault("Permissions-Policy", "geolocation=(self), camera=(self), microphone=()")
        if request.url.path in ("/docs", "/redoc"):
            # Swagger UI / ReDoc load their assets from jsDelivr.
            h.setdefault(
                "Content-Security-Policy",
                "default-src 'self'; script-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net; "
                "style-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net; "
                "img-src 'self' data: https://fastapi.tiangolo.com; frame-ancestors 'none'",
            )
        else:
            h.setdefault("Content-Security-Policy", "default-src 'none'; frame-ancestors 'none'")
        if settings.app_env == "prod":
            h.setdefault("Strict-Transport-Security", "max-age=63072000; includeSubDomains")
        if request.url.path.startswith(settings.api_prefix):
            h.setdefault("Cache-Control", "no-store")
        return response

    # Registered last => runs first (outermost).
    @app.middleware("http")
    async def request_context(request: Request, call_next: CallNext) -> Response:
        request_id = request.headers.get("x-request-id") or uuid.uuid4().hex
        if len(request_id) > 64 or not request_id.replace("-", "").isalnum():
            request_id = uuid.uuid4().hex
        structlog.contextvars.clear_contextvars()
        structlog.contextvars.bind_contextvars(request_id=request_id)
        start = time.perf_counter()
        response = await call_next(request)
        duration_ms = round((time.perf_counter() - start) * 1000, 1)
        response.headers["X-Request-ID"] = request_id
        # Path only (no query string: it may carry tokens); no client IP (PII).
        log.info(
            "request",
            method=request.method,
            path=request.url.path,
            status_code=response.status_code,
            duration_ms=duration_ms,
        )
        return response
