"""Google sign-in with the token exchange stubbed (no network)."""

from __future__ import annotations

from typing import Any
from urllib.parse import parse_qs, urlsplit

import pytest
from httpx import AsyncClient
from pydantic import SecretStr
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.modules.auth import google
from app.modules.auth.models import OAuthIdentity
from tests.conftest import API


@pytest.fixture
def google_on(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    s = get_settings()
    monkeypatch.setattr(s, "google_oauth_enabled", True)
    monkeypatch.setattr(s, "google_client_id", "test-client.apps.googleusercontent.com")
    monkeypatch.setattr(s, "google_client_secret", SecretStr("test-secret"))
    claims: dict[str, Any] = {}

    async def fake_exchange(settings: Any, code: str, verifier: str) -> dict[str, Any]:
        assert code == "the-code" and len(verifier) >= 43
        return claims

    monkeypatch.setattr(google, "exchange_code", fake_exchange)
    return claims


async def _start(client: AsyncClient, next_path: str = "/account") -> tuple[str, str]:
    r = await client.get(f"{API}/auth/google/start", params={"next": next_path})
    assert r.status_code == 302
    q = parse_qs(urlsplit(r.headers["location"]).query)
    assert q["code_challenge_method"] == ["S256"]
    return q["state"][0], q["nonce"][0]


async def test_disabled_by_default(client: AsyncClient) -> None:
    assert (await client.get(f"{API}/auth/providers")).json() == {"google": False}
    assert (await client.get(f"{API}/auth/google/start")).status_code == 404


async def test_new_user_signs_in(
    client: AsyncClient, google_on: dict[str, Any], db: AsyncSession
) -> None:
    state, nonce = await _start(client)
    google_on.update(
        sub="g-123",
        email="New.Person@gmail.com",
        email_verified=True,
        name="New Person",
        nonce=nonce,
    )
    r = await client.get(f"{API}/auth/google/callback", params={"code": "the-code", "state": state})
    assert r.status_code == 302
    assert r.headers["location"].endswith("/account")
    me = (await client.get(f"{API}/me")).json()
    assert me["email"] == "new.person@gmail.com"
    assert me["has_password"] is False
    assert me["date_of_birth"] is None  # must be collected before booking
    assert set(me["pending_legal"]) == {"terms", "privacy"}
    ident = await db.scalar(select(OAuthIdentity).where(OAuthIdentity.subject == "g-123"))
    assert ident is not None


async def test_state_mismatch_rejected(client: AsyncClient, google_on: dict[str, Any]) -> None:
    await _start(client)
    r = await client.get(
        f"{API}/auth/google/callback", params={"code": "the-code", "state": "forged"}
    )
    assert r.status_code == 302 and "error=google_failed" in r.headers["location"]


async def test_nonce_and_unverified_email_rejected(
    client: AsyncClient, google_on: dict[str, Any]
) -> None:
    state, nonce = await _start(client)
    google_on.update(sub="g-1", email="x@gmail.com", email_verified=False, nonce=nonce)
    r = await client.get(f"{API}/auth/google/callback", params={"code": "the-code", "state": state})
    assert "error=google_failed" in r.headers["location"]


async def test_links_existing_account_and_honours_mfa(
    client: AsyncClient, google_on: dict[str, Any], make_user
) -> None:
    mu = await make_user(mfa=True)
    state, nonce = await _start(client)
    google_on.update(sub="g-777", email=mu.email, email_verified=True, nonce=nonce)
    r = await client.get(f"{API}/auth/google/callback", params={"code": "the-code", "state": state})
    assert r.headers["location"].endswith("/login?mfa=1")
    assert (await client.get(f"{API}/me")).status_code == 401  # MFA still required
    r = await client.post(f"{API}/auth/mfa/challenge", json={"code": mu.totp()})
    assert r.status_code == 200


async def test_open_redirect_blocked(client: AsyncClient, google_on: dict[str, Any]) -> None:
    state, nonce = await _start(client, next_path="//evil.example/phish")
    google_on.update(sub="g-9", email="r@gmail.com", email_verified=True, nonce=nonce)
    r = await client.get(f"{API}/auth/google/callback", params={"code": "the-code", "state": state})
    assert r.headers["location"] == f"{get_settings().app_base_url}/"
