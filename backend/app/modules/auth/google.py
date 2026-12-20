"""Optional "Sign in with Google" (OpenID Connect, authorization code + PKCE).

Disabled unless GOOGLE_OAUTH_ENABLED=true and client credentials are set. Accounts created
this way have no password and no date of birth; the app asks for the date of birth and legal
acceptance before they can book.
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import secrets
from datetime import timedelta
from typing import Any
from urllib.parse import urlencode

import httpx
import jwt
import structlog
from fastapi import APIRouter, Cookie, Depends, Query
from fastapi.responses import RedirectResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.clock import utcnow
from app.core.config import Settings, get_settings
from app.core.db import get_session
from app.core.errors import NotFound
from app.core.ratelimit import LOGIN_LIMIT, rate_limit
from app.core.security import decode_jwt, encode_jwt
from app.modules.auth import service
from app.modules.auth.cookies import set_mfa_cookie, set_session_cookies
from app.modules.auth.models import OAuthIdentity
from app.modules.users.models import User, UserStatus

log = structlog.get_logger(__name__)

AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"  # noqa: S105  (URL, not a secret)
JWKS_URL = "https://www.googleapis.com/oauth2/v3/certs"
ISSUERS = ("accounts.google.com", "https://accounts.google.com")
STATE_COOKIE = "cb_oauth"

router = APIRouter(prefix="/auth/google", tags=["auth"])
_jwks_client: jwt.PyJWKClient | None = None


def _require_enabled(settings: Settings = Depends(get_settings)) -> Settings:
    if not settings.google_enabled:
        raise NotFound("Google sign-in is not enabled.")
    return settings


def _redirect_uri(settings: Settings) -> str:
    return f"{settings.app_base_url}{settings.api_prefix}/auth/google/callback"


def _safe_next(path: str | None) -> str:
    # Only same-site relative paths: prevents open redirects.
    if not path or not path.startswith("/") or path.startswith("//") or "\\" in path:
        return "/"
    return path


@router.get("/start", dependencies=[Depends(rate_limit(LOGIN_LIMIT))])
async def start(
    next: str | None = Query(default=None, max_length=300),
    settings: Settings = Depends(_require_enabled),
) -> RedirectResponse:
    state = secrets.token_urlsafe(24)
    nonce = secrets.token_urlsafe(24)
    verifier = secrets.token_urlsafe(48)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=")
    params = {
        "client_id": settings.google_client_id,
        "redirect_uri": _redirect_uri(settings),
        "response_type": "code",
        "scope": "openid email profile",
        "state": state,
        "nonce": nonce,
        "code_challenge": challenge.decode(),
        "code_challenge_method": "S256",
        "prompt": "select_account",
    }
    resp = RedirectResponse(f"{AUTH_URL}?{urlencode(params)}", status_code=302)
    cookie = encode_jwt(
        {
            "sub": "oauth",
            "typ": "oauth",
            "state": state,
            "nonce": nonce,
            "verifier": verifier,
            "next": _safe_next(next),
        },
        timedelta(minutes=10),
    )
    resp.set_cookie(
        STATE_COOKIE,
        cookie,
        max_age=600,
        path=f"{settings.api_prefix}/auth/google",
        secure=settings.cookie_secure,
        httponly=True,
        samesite="lax",
    )
    return resp


async def _verify_id_token(settings: Settings, id_token: str) -> dict[str, Any]:
    global _jwks_client  # noqa: PLW0603
    if _jwks_client is None:
        _jwks_client = jwt.PyJWKClient(JWKS_URL, cache_keys=True)
    client = _jwks_client
    key = await asyncio.to_thread(client.get_signing_key_from_jwt, id_token)
    claims: dict[str, Any] = jwt.decode(
        id_token,
        key.key,
        algorithms=["RS256"],
        audience=settings.google_client_id,
        options={"require": ["iss", "sub", "aud", "exp", "iat"]},
    )
    if claims.get("iss") not in ISSUERS:
        raise jwt.InvalidIssuerError("bad issuer")
    return claims


async def exchange_code(settings: Settings, code: str, verifier: str) -> dict[str, Any]:
    """Swap the authorization code for tokens and return verified ID-token claims."""
    async with httpx.AsyncClient(timeout=10) as client:
        token_resp = await client.post(
            TOKEN_URL,
            data={
                "code": code,
                "client_id": settings.google_client_id,
                "client_secret": settings.google_client_secret.get_secret_value(),
                "redirect_uri": _redirect_uri(settings),
                "grant_type": "authorization_code",
                "code_verifier": verifier,
            },
        )
    token_resp.raise_for_status()
    return await _verify_id_token(settings, token_resp.json()["id_token"])


def _fail(settings: Settings, code: str) -> RedirectResponse:
    return RedirectResponse(f"{settings.app_base_url}/login?error={code}", status_code=302)


@router.get("/callback")
async def callback(
    code: str | None = Query(default=None, max_length=2048),
    state: str | None = Query(default=None, max_length=256),
    error: str | None = Query(default=None, max_length=256),
    cb_oauth: str | None = Cookie(default=None),
    settings: Settings = Depends(_require_enabled),
    session: AsyncSession = Depends(get_session),
) -> RedirectResponse:
    return await _callback(code, state, error, cb_oauth, settings, session)


async def _callback(
    code: str | None,
    state: str | None,
    error: str | None,
    cookie: str | None,
    settings: Settings,
    session: AsyncSession,
) -> RedirectResponse:
    stored = decode_jwt(cookie or "", expected_type="oauth")
    if (
        error
        or not code
        or not state
        or stored is None
        or not secrets.compare_digest(stored["state"], state)
    ):
        return _fail(settings, "google_failed")

    try:
        claims = await exchange_code(settings, code, str(stored["verifier"]))
    except (httpx.HTTPError, KeyError, ValueError, jwt.PyJWTError):
        log.warning("google_token_exchange_failed")
        return _fail(settings, "google_failed")

    if claims.get("nonce") != stored["nonce"] or not claims.get("email_verified"):
        return _fail(settings, "google_failed")

    user = await _find_or_create(session, claims)
    if user.status == UserStatus.SUSPENDED:
        await session.rollback()
        return _fail(settings, "account_suspended")

    next_path = _safe_next(stored.get("next"))
    if user.mfa_enabled:
        await session.commit()
        resp = RedirectResponse(f"{settings.app_base_url}/login?mfa=1", status_code=302)
        set_mfa_cookie(resp, settings, service.mfa_challenge_token(settings, user))
        return resp

    issued = await service.start_session(session, settings, user, ["google"])
    await session.commit()
    resp = RedirectResponse(f"{settings.app_base_url}{next_path}", status_code=302)
    set_session_cookies(resp, settings, access=issued.access, refresh=issued.refresh)
    resp.delete_cookie(STATE_COOKIE, path=f"{settings.api_prefix}/auth/google")
    return resp


async def _find_or_create(session: AsyncSession, claims: dict[str, Any]) -> User:
    identity = await session.scalar(
        select(OAuthIdentity).where(
            OAuthIdentity.provider == "google", OAuthIdentity.subject == claims["sub"]
        )
    )
    if identity is not None:
        user = await session.get(User, identity.user_id)
        if user is not None and user.status != UserStatus.DELETED:
            return user

    email = str(claims["email"]).lower()
    user = await session.scalar(select(User).where(User.email == email))
    if user is None or user.status == UserStatus.DELETED:
        user = User(
            email=email,
            full_name=str(claims.get("name") or email.split("@")[0])[:120],
            email_verified_at=utcnow(),
        )
        session.add(user)
        await session.flush()
    elif user.email_verified_at is None:
        # Google has verified control of this address.
        user.email_verified_at = utcnow()
    session.add(OAuthIdentity(user_id=user.id, provider="google", subject=str(claims["sub"])))
    return user
