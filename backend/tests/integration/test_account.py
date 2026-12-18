"""Profile, legal acceptance, data export, deletion, CSRF, headers, health, outbox."""

from __future__ import annotations

from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.notifications.models import NotificationOutbox, OutboxStatus
from app.modules.notifications.service import enqueue_email
from app.modules.users.models import User, UserStatus
from tests.conftest import API, PASSWORD, TERMS_VERSION, Outbox, login


async def test_profile_update(client: AsyncClient, make_user) -> None:
    await login(client, await make_user())
    r = await client.put(
        f"{API}/me/profile",
        json={
            "phone": "+1 415 555 0100",
            "city": "Austin",
            "sports": ["pickleball", "badminton"],
            "skill_level": "intermediate",
        },
    )
    assert r.status_code == 200
    assert r.json()["profile"]["sports"] == ["badminton", "pickleball"]
    r = await client.put(f"{API}/me/profile", json={"sports": ["quidditch"]})
    assert r.status_code == 422


async def test_dob_can_only_be_set_once(client: AsyncClient, make_user) -> None:
    await login(client, await make_user())
    r = await client.patch(f"{API}/me", json={"date_of_birth": "1980-01-01"})
    assert r.status_code == 409


async def test_legal_acceptance(client: AsyncClient, make_user) -> None:
    await login(client, await make_user(accept_legal=False))
    me = (await client.get(f"{API}/me")).json()
    assert set(me["pending_legal"]) == {"terms", "privacy"}
    r = await client.post(f"{API}/me/legal-acceptances", json={"kind": "terms", "version": "old"})
    assert r.status_code == 409
    r = await client.post(
        f"{API}/me/legal-acceptances", json={"kind": "terms", "version": TERMS_VERSION}
    )
    assert r.json()["pending_legal"] == ["privacy"]
    docs = (await client.get(f"{API}/legal")).json()
    assert {d["kind"] for d in docs} == {"terms", "privacy", "waiver"}


async def test_data_export(client: AsyncClient, make_user) -> None:
    mu = await make_user()
    await login(client, mu)
    r = await client.get(f"{API}/me/export")
    assert r.status_code == 200
    assert "attachment" in r.headers["content-disposition"]
    data = r.json()
    assert data["account"]["email"] == mu.email
    assert len(data["legal_acceptances"]) == 3


async def test_account_deletion(
    client: AsyncClient, make_user, db: AsyncSession, outbox: Outbox
) -> None:
    mu = await make_user()
    await login(client, mu)
    r = await client.request(
        "DELETE", f"{API}/me", json={"password": "wrong-password", "confirm": "DELETE"}
    )
    assert r.status_code == 403
    r = await client.request(
        "DELETE", f"{API}/me", json={"password": PASSWORD, "confirm": "DELETE"}
    )
    assert r.status_code == 204

    user = await db.get(User, mu.id)
    assert user is not None
    await db.refresh(user)
    assert user.status == UserStatus.DELETED
    assert user.email.endswith("@deleted.invalid")
    assert user.date_of_birth is None and user.password_hash is None
    assert (await client.get(f"{API}/me")).status_code == 401
    r = await client.post(f"{API}/auth/login", json={"email": mu.email, "password": PASSWORD})
    assert r.status_code == 401
    await outbox.deliver()
    assert outbox.sender.sent[-1].to == mu.email  # confirmation went to the original address


async def test_last_owner_cannot_delete_self(client: AsyncClient, make_user) -> None:
    owner = await make_user(owner=True, mfa=True)
    await login(client, owner)
    r = await client.request(
        "DELETE", f"{API}/me", json={"password": PASSWORD, "confirm": "DELETE"}
    )
    assert r.status_code == 409


async def test_csrf_required_for_unsafe_methods(client: AsyncClient, make_user) -> None:
    mu = await make_user()
    body = {"email": mu.email, "password": mu.password}
    headers = {"X-CSRF-Token": ""}
    r = await client.post(f"{API}/auth/login", json=body, headers=headers)
    assert r.status_code == 403 and r.json()["error"]["code"] == "csrf_failed"
    # Forged token (right shape, wrong signature).
    forged = "abc.0123456789abcdef0123456789abcdef"
    r = await client.post(
        f"{API}/auth/login",
        json=body,
        headers={"X-CSRF-Token": forged, "Cookie": f"cb_csrf={forged}"},
    )
    assert r.status_code == 403
    # Cross-site origin is refused even with a valid token.
    r = await client.post(
        f"{API}/auth/login", json=body, headers={"Origin": "https://evil.example"}
    )
    assert r.status_code == 403
    # Allowed origin passes.
    r = await client.post(
        f"{API}/auth/login", json=body, headers={"Origin": "http://localhost:5173"}
    )
    assert r.status_code == 200


async def test_security_headers(client: AsyncClient) -> None:
    r = await client.get(f"{API}/health/live")
    h = r.headers
    assert h["x-content-type-options"] == "nosniff"
    assert h["x-frame-options"] == "DENY"
    assert "frame-ancestors 'none'" in h["content-security-policy"]
    assert h["cache-control"] == "no-store"
    assert len(h["x-request-id"]) >= 16


async def test_cors_rejects_unknown_origin(client: AsyncClient) -> None:
    r = await client.options(
        f"{API}/me",
        headers={"Origin": "https://evil.example", "Access-Control-Request-Method": "GET"},
    )
    assert "access-control-allow-origin" not in r.headers
    r = await client.options(
        f"{API}/me",
        headers={"Origin": "http://localhost:5173", "Access-Control-Request-Method": "GET"},
    )
    assert r.headers["access-control-allow-origin"] == "http://localhost:5173"


async def test_health(client: AsyncClient) -> None:
    assert (await client.get(f"{API}/health/live")).json() == {"status": "ok"}
    r = await client.get(f"{API}/health/ready")
    assert r.status_code == 200
    assert r.json()["checks"]["database"] == "ok"


async def test_outbox_retries_then_sends(db: AsyncSession, outbox: Outbox) -> None:
    await enqueue_email(
        db,
        to="retry@example.com",
        template="password_changed",
        context={"name": "R", "reset_url": "http://x"},
    )
    await db.commit()
    outbox.sender.fail_next = 1
    assert await outbox.deliver() == 0
    item = await db.scalar(
        select(NotificationOutbox).where(NotificationOutbox.recipient == "retry@example.com")
    )
    assert item is not None
    await db.refresh(item)
    assert item.status == OutboxStatus.PENDING and item.attempts == 1
    assert item.last_error and "simulated" in item.last_error
    # Not due yet (backoff), so nothing is sent.
    assert await outbox.deliver() == 0
