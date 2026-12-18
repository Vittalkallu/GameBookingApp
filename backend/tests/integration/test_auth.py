from __future__ import annotations

from datetime import UTC, date, datetime, timedelta

import pyotp
from httpx import AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.clock import FrozenClock
from app.modules.auth.cookies import REFRESH_COOKIE
from app.modules.users.models import User
from tests.conftest import (
    API,
    PASSWORD,
    TERMS_VERSION,
    Outbox,
    get_with_cookies,
    login,
    post_with_cookies,
)


def signup_body(email: str, **overrides: object) -> dict[str, object]:
    body: dict[str, object] = {
        "email": email,
        "password": PASSWORD,
        "full_name": "Pat Player",
        "date_of_birth": "1995-03-14",
        "accept_terms_version": TERMS_VERSION,
        "accept_privacy_version": TERMS_VERSION,
    }
    body.update(overrides)
    return body


async def test_signup_verify_login_flow(client: AsyncClient, outbox: Outbox) -> None:
    email = "pat@example.com"
    r = await client.post(f"{API}/auth/signup", json=signup_body(email))
    assert r.status_code == 202

    # Unverified accounts cannot sign in.
    r = await client.post(f"{API}/auth/login", json={"email": email, "password": PASSWORD})
    assert r.status_code == 403
    assert r.json()["error"]["code"] == "email_not_verified"

    token = await outbox.last_link(email, "/verify-email")
    r = await client.post(f"{API}/auth/verify-email", json={"token": token})
    assert r.status_code == 200

    # Verification links are single-use.
    r = await client.post(f"{API}/auth/verify-email", json={"token": token})
    assert r.status_code == 400

    r = await client.post(f"{API}/auth/login", json={"email": email, "password": PASSWORD})
    assert r.status_code == 200
    assert r.json()["status"] == "ok"
    set_cookie = r.headers.get_list("set-cookie")
    access = next(c for c in set_cookie if c.startswith("cb_access="))
    refresh = next(c for c in set_cookie if c.startswith("cb_refresh="))
    for c in (access, refresh):
        assert "HttpOnly" in c and "Secure" in c
    assert "SameSite=lax" in access and "Path=/api" in access
    assert "SameSite=strict" in refresh and "Path=/api/v1/auth" in refresh

    me = (await client.get(f"{API}/me")).json()
    assert me["email"] == email
    assert me["email_verified"] is True
    assert me["pending_legal"] == []
    assert me["mfa_enrollment_required"] is False


async def test_signup_does_not_reveal_existing_email(
    client: AsyncClient, outbox: Outbox, make_user, db: AsyncSession
) -> None:
    mu = await make_user()
    r = await client.post(f"{API}/auth/signup", json=signup_body(mu.email.upper()))
    assert r.status_code == 202
    await outbox.deliver()
    assert outbox.sender.sent[-1].subject.startswith("Someone tried to sign up")
    count = await db.scalar(select(func.count()).where(User.email == mu.email))
    assert count == 1


async def test_signup_validation(client: AsyncClient) -> None:
    # Under 18.
    today = datetime.now(UTC).date()
    minor = date(today.year - 17, today.month, min(today.day, 28)).isoformat()
    r = await client.post(
        f"{API}/auth/signup", json=signup_body("kid@example.com", date_of_birth=minor)
    )
    assert r.status_code == 422
    assert "18" in str(r.json()["error"]["details"])
    # Weak password.
    r = await client.post(f"{API}/auth/signup", json=signup_body("a@example.com", password="short"))
    assert r.status_code == 422
    r = await client.post(
        f"{API}/auth/signup", json=signup_body("a@example.com", password="password123")
    )
    assert r.status_code == 422
    # Passwords are never echoed back in validation errors.
    assert "password123" not in r.text
    # Stale terms version.
    r = await client.post(
        f"{API}/auth/signup", json=signup_body("a@example.com", accept_terms_version="2020-01-01")
    )
    assert r.status_code == 409
    assert r.json()["error"]["code"] == "legal_version_outdated"


async def test_login_wrong_password_is_generic(client: AsyncClient, make_user) -> None:
    mu = await make_user()
    r1 = await client.post(
        f"{API}/auth/login", json={"email": mu.email, "password": "nope-nope-nope"}
    )
    r2 = await client.post(
        f"{API}/auth/login", json={"email": "nobody@example.com", "password": "nope-nope-nope"}
    )
    assert r1.status_code == r2.status_code == 401
    assert r1.json() == r2.json()


async def test_account_lockout_and_expiry(
    client: AsyncClient, make_user, frozen_clock: FrozenClock
) -> None:
    mu = await make_user()
    for _ in range(5):
        r = await client.post(
            f"{API}/auth/login", json={"email": mu.email, "password": "bad-password!"}
        )
        assert r.status_code == 401
    # Locked: even the right password is refused.
    r = await client.post(f"{API}/auth/login", json={"email": mu.email, "password": PASSWORD})
    assert r.status_code == 429
    assert r.json()["error"]["code"] == "account_locked"
    assert int(r.headers["Retry-After"]) > 0

    frozen_clock.advance(timedelta(minutes=16))
    r = await client.post(f"{API}/auth/login", json={"email": mu.email, "password": PASSWORD})
    assert r.status_code == 200


async def test_login_ip_rate_limit(client: AsyncClient) -> None:
    codes = []
    for _ in range(22):
        r = await client.post(
            f"{API}/auth/login", json={"email": "x@example.com", "password": "whatever-123"}
        )
        codes.append(r.status_code)
    assert 429 in codes


async def test_refresh_rotation_and_reuse_detection(
    client: AsyncClient, make_user, frozen_clock: FrozenClock
) -> None:
    mu = await make_user()
    await login(client, mu)
    old_refresh = client.cookies.get(REFRESH_COOKIE)

    r = await client.post(f"{API}/auth/refresh")
    assert r.status_code == 200
    assert client.cookies.get(REFRESH_COOKIE) != old_refresh

    # Replaying the old token within the grace window: harmless "retry" signal.
    r = await post_with_cookies(client, f"{API}/auth/refresh", {REFRESH_COOKIE: old_refresh})
    assert r.status_code == 409
    assert r.json()["error"]["code"] == "refresh_superseded"

    # Replaying it later: treated as theft; the whole session family is revoked.
    frozen_clock.advance(timedelta(seconds=60))
    r = await post_with_cookies(client, f"{API}/auth/refresh", {REFRESH_COOKIE: old_refresh})
    assert r.status_code == 401
    r = await client.get(f"{API}/me")
    assert r.status_code == 401


async def test_access_token_expires(
    client: AsyncClient, make_user, frozen_clock: FrozenClock
) -> None:
    mu = await make_user()
    await login(client, mu)
    assert (await client.get(f"{API}/me")).status_code == 200
    frozen_clock.advance(timedelta(minutes=11))
    assert (await client.get(f"{API}/me")).status_code == 401
    assert (await client.post(f"{API}/auth/refresh")).status_code == 200
    assert (await client.get(f"{API}/me")).status_code == 200


async def test_logout_kills_access_token_immediately(client: AsyncClient, make_user) -> None:
    mu = await make_user()
    await login(client, mu)
    access = client.cookies.get("cb_access")
    r = await client.post(f"{API}/auth/logout")
    assert r.status_code == 204
    r = await get_with_cookies(client, f"{API}/me", {"cb_access": access})
    assert r.status_code == 401


async def test_password_reset_flow(
    client: AsyncClient, new_client, outbox: Outbox, make_user
) -> None:
    mu = await make_user()
    other_device = await new_client()
    await login(other_device, mu)

    r = await client.post(f"{API}/auth/forgot-password", json={"email": mu.email})
    assert r.status_code == 202
    token = await outbox.last_link(mu.email, "/reset-password")

    new_pw = "a-brand-new-passphrase"
    r = await client.post(
        f"{API}/auth/reset-password", json={"token": token, "new_password": new_pw}
    )
    assert r.status_code == 200
    # Single use.
    r = await client.post(
        f"{API}/auth/reset-password", json={"token": token, "new_password": new_pw}
    )
    assert r.status_code == 400
    # Other sessions were revoked.
    assert (await other_device.get(f"{API}/me")).status_code == 401
    # Old password no longer works, new one does.
    r = await client.post(f"{API}/auth/login", json={"email": mu.email, "password": PASSWORD})
    assert r.status_code == 401
    r = await client.post(f"{API}/auth/login", json={"email": mu.email, "password": new_pw})
    assert r.status_code == 200
    await outbox.deliver()
    assert any("password was changed" in m.subject for m in outbox.sender.sent)


async def test_forgot_password_unknown_email_sends_nothing(
    client: AsyncClient, outbox: Outbox
) -> None:
    r = await client.post(f"{API}/auth/forgot-password", json={"email": "ghost@example.com"})
    assert r.status_code == 202
    assert await outbox.deliver() == 0


async def test_change_password_keeps_current_session(
    client: AsyncClient, new_client, make_user
) -> None:
    mu = await make_user()
    await login(client, mu)
    other = await new_client()
    await login(other, mu)
    r = await client.post(
        f"{API}/auth/change-password",
        json={"current_password": PASSWORD, "new_password": "another-good-passphrase"},
    )
    assert r.status_code == 200
    assert (await client.get(f"{API}/me")).status_code == 200
    assert (await other.get(f"{API}/me")).status_code == 401


async def test_mfa_enrolment_login_and_replay(
    client: AsyncClient, make_user, frozen_clock: FrozenClock
) -> None:
    mu = await make_user()
    await login(client, mu)

    r = await client.post(f"{API}/auth/mfa/setup")
    assert r.status_code == 200
    setup = r.json()
    assert setup["otpauth_uri"].startswith("otpauth://totp/CourtBook")
    assert setup["qr_svg"].startswith("data:image/svg+xml;base64,")
    totp = pyotp.TOTP(setup["secret"])

    r = await client.post(f"{API}/auth/mfa/enable", json={"code": "000000"})
    assert r.status_code == 400
    r = await client.post(f"{API}/auth/mfa/enable", json={"code": totp.at(frozen_clock.now())})
    assert r.status_code == 200
    codes = r.json()["recovery_codes"]
    assert len(codes) == 10 and r.json()["user"]["mfa_enabled"] is True

    await client.post(f"{API}/auth/logout")
    frozen_clock.advance(timedelta(seconds=30))

    r = await client.post(f"{API}/auth/login", json={"email": mu.email, "password": PASSWORD})
    assert r.json() == {"status": "mfa_required", "user": None}
    assert (await client.get(f"{API}/me")).status_code == 401  # no session yet

    r = await client.post(f"{API}/auth/mfa/challenge", json={"code": "123456"})
    assert r.status_code == 400
    code = totp.at(frozen_clock.now())
    r = await client.post(f"{API}/auth/mfa/challenge", json={"code": code})
    assert r.status_code == 200 and r.json()["status"] == "ok"

    # The same code can't be used twice (replay protection).
    await client.post(f"{API}/auth/logout")
    await client.post(f"{API}/auth/login", json={"email": mu.email, "password": PASSWORD})
    r = await client.post(f"{API}/auth/mfa/challenge", json={"code": code})
    assert r.status_code == 400

    # A recovery code works exactly once.
    r = await client.post(f"{API}/auth/mfa/challenge", json={"recovery_code": codes[0].upper()})
    assert r.status_code == 200
    await client.post(f"{API}/auth/logout")
    await client.post(f"{API}/auth/login", json={"email": mu.email, "password": PASSWORD})
    r = await client.post(f"{API}/auth/mfa/challenge", json={"recovery_code": codes[0]})
    assert r.status_code == 400


async def test_mfa_challenge_requires_login_step(client: AsyncClient) -> None:
    r = await client.post(f"{API}/auth/mfa/challenge", json={"code": "123456"})
    assert r.status_code == 401
    assert r.json()["error"]["code"] == "mfa_expired"


async def test_mfa_disable(client: AsyncClient, make_user, frozen_clock: FrozenClock) -> None:
    mu = await make_user(mfa=True)
    await login(client, mu)
    frozen_clock.advance(timedelta(seconds=30))
    r = await client.post(
        f"{API}/auth/mfa/disable", json={"password": "wrong-password", "code": mu.totp()}
    )
    assert r.status_code == 403
    r = await client.post(f"{API}/auth/mfa/disable", json={"password": PASSWORD, "code": mu.totp()})
    assert r.status_code == 200
    assert r.json()["mfa_enabled"] is False
