"""Shared fixtures.

Integration tests run against the real PostgreSQL test database (TEST_POSTGRES_DB). Each test
runs inside one outer transaction that is rolled back afterwards; application commits become
SAVEPOINT releases, so tests are isolated and leave no data behind.
"""

from __future__ import annotations

import os

os.environ["APP_ENV"] = "test"
os.environ["JOBS_ENABLED"] = "false"

import re
import subprocess
import uuid
from collections.abc import AsyncIterator, Iterator
from dataclasses import dataclass
from datetime import UTC, date, datetime
from pathlib import Path

import pyotp
import pytest
from httpx import ASGITransport, AsyncClient, Response
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import (
    AsyncConnection,
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.pool import NullPool

from app.adapters.email import MemorySender
from app.adapters.geocoding import NoGeocoder
from app.adapters.storage import MemoryStorage
from app.core import clock as clock_mod
from app.core.clock import FrozenClock, SystemClock
from app.core.config import get_settings
from app.core.db import get_session
from app.core.ratelimit import get_rate_limiter
from app.core.security import encrypt_secret, hash_password
from app.main import create_app
from app.modules.courts.models import Court, OpeningHours
from app.modules.facilities.models import Facility, FacilityMember, FacilityRole, FacilityStatus
from app.modules.legal.models import LegalAcceptance, LegalDocument
from app.modules.notifications.service import dispatch_pending
from app.modules.users.models import PlatformRole, User

BACKEND = Path(__file__).resolve().parent.parent
API = "/api/v1"
PASSWORD = "correct-horse-battery"
TERMS_VERSION = "2026-12-01"


@pytest.fixture(scope="session", autouse=True)
def _migrate_test_db() -> None:
    """Recreate the test schema from migrations once per test session."""
    subprocess.run(
        ["uv", "run", "alembic", "-x", "test=1", "downgrade", "base"],
        cwd=BACKEND,
        check=True,
        capture_output=True,
    )
    subprocess.run(
        ["uv", "run", "alembic", "-x", "test=1", "upgrade", "head"],
        cwd=BACKEND,
        check=True,
        capture_output=True,
    )


@pytest.fixture(scope="session")
async def engine() -> AsyncIterator[AsyncEngine]:
    eng = create_async_engine(get_settings().database_url(test=True), poolclass=NullPool)
    yield eng
    await eng.dispose()


@pytest.fixture
async def conn(engine: AsyncEngine) -> AsyncIterator[AsyncConnection]:
    async with engine.connect() as connection:
        trans = await connection.begin()
        yield connection
        await trans.rollback()


@pytest.fixture
def sessionmaker(conn: AsyncConnection) -> async_sessionmaker[AsyncSession]:
    return async_sessionmaker(
        bind=conn, expire_on_commit=False, join_transaction_mode="create_savepoint"
    )


@pytest.fixture
async def db(sessionmaker: async_sessionmaker[AsyncSession]) -> AsyncIterator[AsyncSession]:
    async with sessionmaker() as session:
        yield session


@pytest.fixture(autouse=True)
def _reset_global_state() -> Iterator[None]:
    get_rate_limiter().reset()
    clock_mod.set_clock(SystemClock())
    yield
    clock_mod.set_clock(SystemClock())


@pytest.fixture
def frozen_clock() -> FrozenClock:
    clk = FrozenClock(datetime.now(UTC).replace(microsecond=0))
    clock_mod.set_clock(clk)
    return clk


@pytest.fixture
def mailbox() -> MemorySender:
    return MemorySender()


@pytest.fixture
def storage() -> MemoryStorage:
    return MemoryStorage()


@pytest.fixture
def app(db: AsyncSession, mailbox: MemorySender, storage: MemoryStorage):  # type: ignore[no-untyped-def]
    application = create_app()
    application.state.senders = {"email": mailbox}
    application.state.storage = storage
    application.state.geocoder = NoGeocoder()

    async def _session() -> AsyncIterator[AsyncSession]:
        try:
            yield db
        except Exception:
            await db.rollback()
            raise

    application.dependency_overrides[get_session] = _session
    return application


async def _new_client(app) -> AsyncClient:  # type: ignore[no-untyped-def]
    c = AsyncClient(transport=ASGITransport(app=app), base_url="https://testserver")
    r = await c.get(f"{API}/auth/csrf")
    c.headers["X-CSRF-Token"] = r.json()["csrf_token"]
    return c


@pytest.fixture
async def client(app) -> AsyncIterator[AsyncClient]:  # type: ignore[no-untyped-def]
    c = await _new_client(app)
    yield c
    await c.aclose()


@pytest.fixture
def new_client(app):  # type: ignore[no-untyped-def]
    """Factory for extra independent clients (separate cookie jars), e.g. a second browser."""
    clients: list[AsyncClient] = []

    async def _make() -> AsyncClient:
        c = await _new_client(app)
        clients.append(c)
        return c

    return _make


@dataclass
class Outbox:
    sessionmaker: async_sessionmaker[AsyncSession]
    sender: MemorySender

    async def deliver(self) -> int:
        return await dispatch_pending(self.sessionmaker, {"email": self.sender})

    async def last_link(self, to: str, path: str) -> str:
        """Deliver pending mail and return the token from the newest `path?token=` link to `to`."""
        await self.deliver()
        for msg in reversed(self.sender.sent):
            if msg.to.lower() == to.lower():
                m = re.search(rf"{re.escape(path)}\?token=([A-Za-z0-9_\-]+)", msg.text)
                if m:
                    return m.group(1)
        raise AssertionError(f"no {path} email to {to}")


@pytest.fixture
def outbox(sessionmaker: async_sessionmaker[AsyncSession], mailbox: MemorySender) -> Outbox:
    return Outbox(sessionmaker, mailbox)


# ------------------------------------------------------------------ data factories


@dataclass
class MadeUser:
    user: User
    id: uuid.UUID
    email: str
    password: str
    totp_secret: str | None = None

    def totp(self, at: datetime | None = None) -> str:
        assert self.totp_secret
        return pyotp.TOTP(self.totp_secret).at(at or clock_mod.utcnow())


@pytest.fixture
def make_user(db: AsyncSession):  # type: ignore[no-untyped-def]
    async def _make(
        *,
        email: str | None = None,
        verified: bool = True,
        owner: bool = False,
        mfa: bool = False,
        accept_legal: bool = True,
    ) -> MadeUser:
        email = email or f"user-{uuid.uuid4().hex[:10]}@example.com"
        secret = pyotp.random_base32() if mfa else None
        user = User(
            email=email,
            full_name="Test User",
            password_hash=hash_password(PASSWORD),
            date_of_birth=date(1990, 5, 17),
            email_verified_at=datetime.now(UTC) if verified else None,
            platform_role=PlatformRole.OWNER if owner else None,
            mfa_secret_enc=encrypt_secret(secret) if secret else None,
            mfa_enabled_at=datetime.now(UTC) if mfa else None,
        )
        db.add(user)
        await db.flush()
        if accept_legal:
            for doc in (await db.scalars(select(LegalDocument))).all():
                db.add(LegalAcceptance(user_id=user.id, document_id=doc.id))
        await db.commit()
        return MadeUser(user=user, id=user.id, email=email, password=PASSWORD, totp_secret=secret)

    return _make


@pytest.fixture
def make_facility(db: AsyncSession):  # type: ignore[no-untyped-def]
    async def _make(
        name: str = "Test Courts",
        *,
        timezone: str = "America/New_York",
        status: FacilityStatus = FacilityStatus.DRAFT,
        manager: User | None = None,
        ready: bool = False,
    ) -> Facility:
        """A facility; `ready=True` also fills in everything submission requires."""
        f = Facility(
            name=name,
            slug=f"{name.lower().replace(' ', '-')}-{uuid.uuid4().hex[:6]}",
            timezone=timezone,
            status=status,
            amenities=[],
        )
        if ready:
            f.description = "Six indoor courts with pro lighting and free parking."
            f.phone = "+1 512 555 0100"
            f.address_line1 = "100 Main St"
            f.city = "Austin"
            f.state = "TX"
            f.postal_code = "78701"
            f.default_hourly_rate_minor = 2000
        db.add(f)
        await db.flush()
        if manager is not None:
            db.add(FacilityMember(facility_id=f.id, user_id=manager.id, role=FacilityRole.MANAGER))
        if ready:
            db.add(Court(facility_id=f.id, name="Court 1", sport="pickleball"))
            for weekday in range(7):
                db.add(
                    OpeningHours(
                        facility_id=f.id, weekday=weekday, open_minute=360, close_minute=1320
                    )
                )
        await db.commit()
        return f

    return _make


@pytest.fixture
def add_member(db: AsyncSession):  # type: ignore[no-untyped-def]
    async def _add(facility: Facility, user: User, role: FacilityRole) -> None:
        db.add(FacilityMember(facility_id=facility.id, user_id=user.id, role=role))
        await db.commit()

    return _add


@dataclass
class ManagedFacility:
    id: uuid.UUID
    manager: MadeUser
    client: AsyncClient

    def url(self, path: str = "") -> str:
        return f"{API}/facilities/{self.id}{path}"


@pytest.fixture
def managed_facility(make_user, make_facility, client):  # type: ignore[no-untyped-def]
    """A signed-in manager (with MFA) and their facility. `ready=True` makes it submittable."""

    async def _make(**kwargs: object) -> ManagedFacility:
        mgr = await make_user(mfa=True)
        f = await make_facility(manager=mgr.user, **kwargs)
        f_id = f.id
        await login(client, mgr)
        return ManagedFacility(id=f_id, manager=mgr, client=client)

    return _make


async def login(client: AsyncClient, mu: MadeUser) -> dict[str, object]:
    """Sign in, completing the MFA step if needed. Returns the final JSON body."""
    r = await client.post(f"{API}/auth/login", json={"email": mu.email, "password": mu.password})
    assert r.status_code == 200, r.text
    body: dict[str, object] = r.json()
    if body["status"] == "mfa_required":
        r = await client.post(f"{API}/auth/mfa/challenge", json={"code": mu.totp()})
        assert r.status_code == 200, r.text
        body = r.json()
    return body


async def post_with_cookies(
    client: AsyncClient, url: str, cookies: dict[str, str], **kwargs: object
) -> Response:
    """POST with an explicit Cookie header (overrides the jar; keeps the CSRF cookie)."""
    jar = {"cb_csrf": client.cookies.get("cb_csrf", "")} | cookies
    header = "; ".join(f"{k}={v}" for k, v in jar.items())
    return await client.post(url, headers={"Cookie": header}, **kwargs)  # type: ignore[arg-type]


async def get_with_cookies(client: AsyncClient, url: str, cookies: dict[str, str]) -> Response:
    header = "; ".join(f"{k}={v}" for k, v in cookies.items())
    return await client.get(url, headers={"Cookie": header})


async def db_now(db: AsyncSession) -> datetime:
    return (await db.execute(text("select now()"))).scalar_one()  # type: ignore[no-any-return]
