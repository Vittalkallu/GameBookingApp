"""Session cookie helpers. All auth cookies are HttpOnly + Secure + SameSite."""

from __future__ import annotations

from fastapi import Response

from app.core.config import Settings
from app.core.deps import ACCESS_COOKIE

REFRESH_COOKIE = "cb_refresh"
MFA_COOKIE = "cb_mfa"


def _auth_path(settings: Settings) -> str:
    return f"{settings.api_prefix}/auth"


def set_session_cookies(
    response: Response, settings: Settings, *, access: str, refresh: str
) -> None:
    response.set_cookie(
        ACCESS_COOKIE,
        access,
        max_age=settings.access_token_ttl_seconds,
        path="/api",
        secure=settings.cookie_secure,
        httponly=True,
        samesite="lax",
    )
    response.set_cookie(
        REFRESH_COOKIE,
        refresh,
        max_age=settings.refresh_token_ttl_days * 86400,
        path=_auth_path(settings),  # only sent to /auth/* endpoints
        secure=settings.cookie_secure,
        httponly=True,
        samesite="strict",
    )


def set_mfa_cookie(response: Response, settings: Settings, token: str) -> None:
    response.set_cookie(
        MFA_COOKIE,
        token,
        max_age=settings.mfa_challenge_ttl_seconds,
        path=f"{_auth_path(settings)}/mfa",
        secure=settings.cookie_secure,
        httponly=True,
        samesite="strict",
    )


def clear_session_cookies(response: Response, settings: Settings) -> None:
    for name, path in (
        (ACCESS_COOKIE, "/api"),
        (REFRESH_COOKIE, _auth_path(settings)),
        (MFA_COOKIE, f"{_auth_path(settings)}/mfa"),
    ):
        response.delete_cookie(
            name, path=path, secure=settings.cookie_secure, httponly=True, samesite="lax"
        )


def clear_mfa_cookie(response: Response, settings: Settings) -> None:
    response.delete_cookie(
        MFA_COOKIE,
        path=f"{_auth_path(settings)}/mfa",
        secure=settings.cookie_secure,
        httponly=True,
        samesite="strict",
    )
