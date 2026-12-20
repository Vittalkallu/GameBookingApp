"""Public search: sport, place, distance, date/time/price filters, visibility."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.clock import FrozenClock
from app.modules.bookings.models import Booking, BookingStatus
from app.modules.courts.models import Court
from app.modules.facilities.models import Facility, FacilityStatus
from app.modules.pricing.models import PriceRule, PriceRuleKind
from app.modules.users.models import User
from tests.conftest import API

NOW = datetime(2027, 6, 1, 12, 0, tzinfo=UTC)  # Tue 08:00 New York
DOWNTOWN = (30.2672, -97.7431)  # Austin


async def _place(
    db: AsyncSession, make_facility, name: str, coords: tuple[float, float], *,
    sport: str = "pickleball", status: FacilityStatus = FacilityStatus.APPROVED,
    city: str = "Austin",
) -> Facility:  # fmt: skip
    f = await make_facility(name, ready=True, status=status)
    f.latitude, f.longitude = coords
    f.city = city
    court = await db.scalar(select(Court).where(Court.facility_id == f.id))
    assert court is not None
    court.sport = sport
    await db.commit()
    return f  # type: ignore[no-any-return]


async def search(client: AsyncClient, **params: object) -> list[str]:
    r = await client.get(f"{API}/public/facilities", params=params)
    assert r.status_code == 200, r.text
    return [i["name"] for i in r.json()["items"]]


async def test_search_filters(
    client: AsyncClient, make_facility, db: AsyncSession, frozen_clock: FrozenClock
) -> None:
    frozen_clock.set(NOW)
    near = await _place(db, make_facility, "Near Pickle", (30.27, -97.75))
    await _place(db, make_facility, "Far Pickle", (30.63, -97.68))  # ~25 mi north
    await _place(db, make_facility, "Shuttle Hall", (30.26, -97.74), sport="badminton")
    await _place(db, make_facility, "Houston Pickle", (29.76, -95.37), city="Houston")
    await _place(db, make_facility, "Hidden Draft", (30.27, -97.74), status=FacilityStatus.DRAFT)
    await _place(
        db, make_facility, "Suspended Club", (30.27, -97.74), status=FacilityStatus.SUSPENDED
    )

    everything = await search(client)
    assert "Hidden Draft" not in everything and "Suspended Club" not in everything
    assert set(everything) >= {"Near Pickle", "Far Pickle", "Shuttle Hall", "Houston Pickle"}

    lat, lng = DOWNTOWN
    r = await client.get(
        f"{API}/public/facilities", params={"lat": lat, "lng": lng, "radius_miles": 10}
    )
    items = r.json()["items"]
    assert [i["name"] for i in items] == ["Near Pickle", "Shuttle Hall"]  # nearest first
    assert [i["distance_miles"] for i in items] == [0.5, 0.5]  # ~0.45 and ~0.53 mi
    assert items[0]["sports"] == ["pickleball"]
    assert await search(client, lat=lat, lng=lng, radius_miles=30, sport="pickleball") == [
        "Near Pickle",
        "Far Pickle",
    ]
    assert await search(client, q="houston") == ["Houston Pickle"]
    assert await search(client, q="78701", sport="badminton") == ["Shuttle Hall"]
    assert await search(client, q="100%") == []  # LIKE wildcards are escaped

    # With a date: only places with a matching open slot, cheapest price and next times.
    db.add(
        PriceRule(
            facility_id=near.id, kind=PriceRuleKind.TIME_WINDOW, label="Peak",
            rate_minor=5000, start_minute=17 * 60, end_minute=22 * 60,
        )
    )  # fmt: skip
    await db.commit()
    r = await client.get(
        f"{API}/public/facilities",
        params={"lat": lat, "lng": lng, "radius_miles": 10, "sport": "pickleball",
                "date": "2027-06-03", "time_from": "18:00", "time_to": "20:00"},
    )  # fmt: skip
    (item,) = r.json()["items"]
    avail = item["availability"]
    assert avail["open_slots"] == 2 and avail["from_price_minor"] == 5000
    assert [s["start_local"] for s in avail["next_slots"]] == ["18:00", "19:00"]
    # A price cap filters it out; an earlier window brings it back at the standard rate.
    assert (
        await search(client, sport="pickleball", q="Near", date="2027-06-03",
                     time_from="18:00", time_to="20:00", max_price_minor=4999)
    ) == []  # fmt: skip
    r = await client.get(
        f"{API}/public/facilities",
        params={"q": "Near", "date": "2027-06-03", "time_from": "09:00", "time_to": "10:00"},
    )
    assert r.json()["items"][0]["availability"]["from_price_minor"] == 2000

    # A booked slot no longer counts.
    court_id = await db.scalar(select(Court.id).where(Court.facility_id == near.id))
    db.add(
        Booking(
            reference="CB-TESTSRCH", facility_id=near.id, court_id=court_id,
            user_id=(await _any_user(db)), status=BookingStatus.CONFIRMED,
            starts_at=datetime(2027, 6, 3, 13, 0, tzinfo=UTC),
            ends_at=datetime(2027, 6, 3, 14, 0, tzinfo=UTC), slot_minutes=60, slot_count=1,
            price_minor=2000, currency="USD", price_lines=[], cancellation_policy=[],
        )
    )  # fmt: skip
    await db.commit()
    assert (
        await search(client, q="Near", date="2027-06-03", time_from="09:00", time_to="10:00")
    ) == []


async def test_search_validation(client: AsyncClient) -> None:
    for params in (
        {"lat": 30.2},
        {"time_from": "09:00"},
        {"date": "2027-06-03", "time_from": "10:00", "time_to": "09:00"},
        {"date": "2027-06-03", "time_from": "9am"},
    ):
        r = await client.get(f"{API}/public/facilities", params=params)
        assert r.status_code == 400, params
    r = await client.get(f"{API}/public/facilities", params={"sport": "curling"})
    assert r.status_code == 422


async def _any_user(db: AsyncSession) -> uuid.UUID:
    user = User(email="booker@example.com", full_name="Booker", password_hash=None)
    db.add(user)
    await db.flush()
    return user.id
