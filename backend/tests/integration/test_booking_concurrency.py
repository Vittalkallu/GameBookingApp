"""No double booking under real concurrency.

Unlike the other integration tests, these commit for real on separate connections (the
point is to race independent transactions), then delete what they created.
"""

from __future__ import annotations

import asyncio
import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.core.config import get_settings
from app.core.errors import Conflict
from app.core.security import hash_password
from app.core.tz import local_to_utc
from app.modules.bookings import service
from app.modules.bookings.models import Booking, BookingStatus
from app.modules.courts.models import Court, OpeningHours
from app.modules.facilities.models import Facility, FacilityStatus
from app.modules.legal.models import LegalAcceptance, LegalDocument
from app.modules.users.models import User

RACERS = 8


@dataclass
class World:
    sm: async_sessionmaker[AsyncSession]
    facility_id: uuid.UUID
    court_id: uuid.UUID
    user_ids: list[uuid.UUID]
    slot: datetime


@pytest.fixture
async def world(engine: AsyncEngine) -> AsyncIterator[World]:
    sm = async_sessionmaker(engine, expire_on_commit=False)
    tag = uuid.uuid4().hex[:8]
    async with sm() as s:
        f = Facility(
            name=f"Race {tag}", slug=f"race-{tag}", timezone="America/New_York",
            status=FacilityStatus.APPROVED, amenities=[], default_hourly_rate_minor=2000,
        )  # fmt: skip
        s.add(f)
        await s.flush()
        court = Court(facility_id=f.id, name="Court 1", sport="pickleball")
        s.add(court)
        s.add_all(
            OpeningHours(facility_id=f.id, weekday=d, open_minute=360, close_minute=1320)
            for d in range(7)
        )
        docs = (await s.scalars(select(LegalDocument))).all()
        users = []
        for i in range(RACERS):
            u = User(
                email=f"racer{i}-{tag}@example.com", full_name=f"Racer {i}",
                password_hash=hash_password("x" * 12), date_of_birth=date(1990, 1, 1),
                email_verified_at=datetime.now(UTC),
            )  # fmt: skip
            s.add(u)
            users.append(u)
        await s.flush()
        for u in users:
            s.add_all(LegalAcceptance(user_id=u.id, document_id=d.id) for d in docs)
        await s.commit()
        # Tomorrow 10:00 in New York: always bookable, whatever the real time is.
        slot = local_to_utc(_tomorrow_ny(), 10 * 60, "America/New_York")
        world = World(sm, f.id, court.id, [u.id for u in users], slot)
    try:
        yield world
    finally:
        async with sm() as s:
            await s.execute(delete(Booking).where(Booking.facility_id == world.facility_id))
            await s.execute(delete(Facility).where(Facility.id == world.facility_id))
            await s.execute(
                delete(LegalAcceptance).where(LegalAcceptance.user_id.in_(world.user_ids))
            )
            await s.execute(delete(User).where(User.id.in_(world.user_ids)))
            await s.commit()


def _tomorrow_ny() -> date:
    return datetime.now(ZoneInfo("America/New_York")).date() + timedelta(days=1)


async def test_concurrent_holds_on_one_slot(world: World) -> None:
    """Eight players click the same slot at once: exactly one gets it."""
    settings = get_settings()
    gate = asyncio.Event()

    async def attempt(user_id: uuid.UUID) -> str:
        async with world.sm() as s:
            user = await s.get(User, user_id)
            assert user is not None
            await gate.wait()
            try:
                await service.hold(
                    s, settings, user, court_id=world.court_id, start=world.slot, slot_count=1
                )
                await s.commit()
                return "won"
            except Conflict as exc:
                await s.rollback()
                assert exc.code == "slot_unavailable"
                return "lost"

    tasks = [asyncio.create_task(attempt(u)) for u in world.user_ids]
    await asyncio.sleep(0.05)
    gate.set()
    results = await asyncio.gather(*tasks)
    assert results.count("won") == 1, results
    assert results.count("lost") == RACERS - 1
    async with world.sm() as s:
        active = (
            await s.scalars(
                select(Booking).where(
                    Booking.facility_id == world.facility_id,
                    Booking.status.in_([BookingStatus.HELD, BookingStatus.CONFIRMED]),
                )
            )
        ).all()
    assert len(active) == 1


async def test_overlapping_multi_slot_holds_race(world: World) -> None:
    """Different but overlapping ranges (10-12 vs 11-13) also can't both win."""
    settings = get_settings()

    async def attempt(user_id: uuid.UUID, start: datetime) -> str:
        async with world.sm() as s:
            user = await s.get(User, user_id)
            assert user is not None
            try:
                await service.hold(
                    s, settings, user, court_id=world.court_id, start=start, slot_count=2
                )
                await s.commit()
                return "won"
            except Conflict:
                await s.rollback()
                return "lost"

    results = await asyncio.gather(
        attempt(world.user_ids[0], world.slot),
        attempt(world.user_ids[1], world.slot + timedelta(hours=1)),
    )
    assert sorted(results) == ["lost", "won"]


async def test_database_rejects_overlap_directly(world: World) -> None:
    """The guarantee lives in PostgreSQL, not only in application code."""

    def booking(start: datetime, hours: int, status: BookingStatus) -> Booking:
        return Booking(
            reference=service.new_reference(), facility_id=world.facility_id,
            court_id=world.court_id, user_id=world.user_ids[0], status=status,
            starts_at=start, ends_at=start + timedelta(hours=hours), slot_minutes=60,
            slot_count=hours, price_minor=0, currency="USD", price_lines=[],
            cancellation_policy=[], hold_expires_at=start,
        )  # fmt: skip

    async with world.sm() as s:
        s.add(booking(world.slot, 2, BookingStatus.CONFIRMED))
        await s.commit()
        # Back to back is fine; cancelled/expired rows don't count.
        s.add(booking(world.slot + timedelta(hours=2), 1, BookingStatus.CONFIRMED))
        s.add(booking(world.slot, 1, BookingStatus.CANCELLED))
        s.add(booking(world.slot, 1, BookingStatus.EXPIRED))
        await s.commit()
        s.add(booking(world.slot + timedelta(hours=1), 1, BookingStatus.HELD))
        with pytest.raises(IntegrityError, match="ex_bookings_no_double_booking"):
            await s.commit()
