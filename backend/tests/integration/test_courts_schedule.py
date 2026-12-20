"""Courts, opening hours, closures and maintenance blocks."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.clock import FrozenClock
from app.modules.audit.models import AuditLog
from tests.conftest import ManagedFacility, login


async def test_court_crud(managed_facility, db: AsyncSession) -> None:
    mf: ManagedFacility = await managed_facility()
    r = await mf.client.post(
        mf.url("/courts"),
        json={"name": "Court 1", "sport": "pickleball", "surface": "Acrylic", "slot_minutes": 30},
    )
    assert r.status_code == 201, r.text
    court = r.json()
    assert court["effective_slot_minutes"] == 30
    assert court["indoor"] is True and court["archived"] is False

    # Names are unique (case-insensitive) among live courts.
    r = await mf.client.post(mf.url("/courts"), json={"name": "court 1", "sport": "tennis"})
    assert r.status_code == 409 and r.json()["error"]["code"] == "court_name_taken"
    other = (
        await mf.client.post(mf.url("/courts"), json={"name": "B", "sport": "badminton"})
    ).json()
    r = await mf.client.patch(mf.url(f"/courts/{other['id']}"), json={"name": "COURT 1"})
    assert r.status_code == 409

    r = await mf.client.patch(
        mf.url(f"/courts/{court['id']}"), json={"slot_minutes": None, "hourly_rate_minor": 1800}
    )
    assert r.json()["effective_slot_minutes"] == 60  # facility default
    assert r.json()["hourly_rate_minor"] == 1800
    entry = await db.scalar(select(AuditLog).where(AuditLog.action == "pricing.court_rate_changed"))
    assert entry is not None
    assert entry.before == {"slot_minutes": 30, "hourly_rate_minor": None}

    facility = (await mf.client.get(mf.url())).json()
    assert facility["sports"] == ["badminton", "pickleball"]

    # Archive: gone from lists (and from sports), name reusable, still listed on request.
    assert (await mf.client.delete(mf.url(f"/courts/{court['id']}"))).status_code == 204
    names = [c["name"] for c in (await mf.client.get(mf.url("/courts"))).json()]
    assert names == ["B"]
    everything = (await mf.client.get(mf.url("/courts?include_archived=true"))).json()
    assert {c["name"]: c["archived"] for c in everything} == {"Court 1": True, "B": False}
    assert (await mf.client.get(mf.url())).json()["sports"] == ["badminton"]
    r = await mf.client.post(mf.url("/courts"), json={"name": "Court 1", "sport": "pickleball"})
    assert r.status_code == 201
    # An archived court can't be edited.
    r = await mf.client.patch(mf.url(f"/courts/{court['id']}"), json={"name": "Zombie"})
    assert r.status_code == 404


@pytest.mark.parametrize(
    "body",
    [
        {"name": "", "sport": "tennis"},
        {"name": "X", "sport": "quidditch"},
        {"name": "X", "sport": "tennis", "slot_minutes": 45},
        {"name": "X", "sport": "tennis", "hourly_rate_minor": 10_000_001},
    ],
)
async def test_court_validation(managed_facility, body: dict[str, object]) -> None:
    mf: ManagedFacility = await managed_facility()
    assert (await mf.client.post(mf.url("/courts"), json=body)).status_code == 422


async def test_opening_hours(managed_facility, db: AsyncSession) -> None:
    mf: ManagedFacility = await managed_facility()
    week = (await mf.client.get(mf.url("/hours"))).json()
    assert [d["intervals"] for d in week["days"]] == [[]] * 7

    r = await mf.client.put(
        mf.url("/hours"),
        json={
            "days": [
                {"weekday": 0, "intervals": [{"open": "14:00", "close": "22:00"},
                                             {"open": "06:00", "close": "12:00"}]},
                {"weekday": 5, "intervals": [{"open": "08:00", "close": "24:00"}]},
            ]
        },
    )  # fmt: skip
    assert r.status_code == 200, r.text
    days = r.json()["days"]
    assert days[0]["intervals"] == [
        {"open": "06:00", "close": "12:00"},
        {"open": "14:00", "close": "22:00"},
    ]
    assert days[5]["intervals"] == [{"open": "08:00", "close": "24:00"}]

    # Days left out keep their hours; an empty list closes the day.
    r = await mf.client.put(mf.url("/hours"), json={"days": [{"weekday": 0, "intervals": []}]})
    assert r.json()["days"][0]["intervals"] == []
    assert r.json()["days"][5]["intervals"] == [{"open": "08:00", "close": "24:00"}]
    assert await db.scalar(select(AuditLog).where(AuditLog.action == "schedule.hours_changed"))


@pytest.mark.parametrize(
    "intervals",
    [
        [{"open": "10:00", "close": "09:00"}],
        [{"open": "06:00", "close": "12:00"}, {"open": "11:00", "close": "13:00"}],
        [{"open": "06:10", "close": "12:00"}],
        [{"open": "25:00", "close": "26:00"}],
        [{"open": "24:00", "close": "24:00"}],
    ],
)
async def test_invalid_hours(managed_facility, intervals: list[dict[str, str]]) -> None:
    mf: ManagedFacility = await managed_facility()
    r = await mf.client.put(
        mf.url("/hours"), json={"days": [{"weekday": 1, "intervals": intervals}]}
    )
    assert r.status_code in (400, 422), r.text


async def test_duplicate_weekday_rejected(managed_facility) -> None:
    mf: ManagedFacility = await managed_facility()
    r = await mf.client.put(
        mf.url("/hours"),
        json={"days": [{"weekday": 1, "intervals": []}, {"weekday": 1, "intervals": []}]},
    )
    assert r.status_code == 422


async def test_closures(managed_facility, frozen_clock: FrozenClock) -> None:
    frozen_clock.set(datetime(2027, 12, 1, 15, tzinfo=UTC))
    mf: ManagedFacility = await managed_facility()
    r = await mf.client.post(
        mf.url("/closures"),
        json={"start_date": "2027-12-24", "end_date": "2027-12-26", "reason": "Holidays"},
    )
    assert r.status_code == 201, r.text
    closure_id = r.json()["id"]
    r = await mf.client.post(
        mf.url("/closures"),
        json={"start_date": "2027-11-01", "end_date": "2027-11-02", "reason": "Past"},
    )
    assert r.status_code == 400 and r.json()["error"]["code"] == "closure_in_past"
    r = await mf.client.post(
        mf.url("/closures"),
        json={"start_date": "2027-12-26", "end_date": "2027-12-24", "reason": "Backwards"},
    )
    assert r.status_code == 422

    assert len((await mf.client.get(mf.url("/closures"))).json()) == 1
    frozen_clock.set(datetime(2028, 1, 5, tzinfo=UTC))
    await login(mf.client, mf.manager)  # the jump expired the access token
    assert (await mf.client.get(mf.url("/closures"))).json() == []
    assert len((await mf.client.get(mf.url("/closures?include_past=true"))).json()) == 1
    assert (await mf.client.delete(mf.url(f"/closures/{closure_id}"))).status_code == 204
    assert (await mf.client.delete(mf.url(f"/closures/{closure_id}"))).status_code == 404


async def test_maintenance_blocks_use_facility_local_time(
    managed_facility, frozen_clock: FrozenClock
) -> None:
    frozen_clock.set(datetime(2027, 3, 1, tzinfo=UTC))
    mf: ManagedFacility = await managed_facility(timezone="America/Chicago")
    court = (await mf.client.post(mf.url("/courts"), json={"name": "C1", "sport": "tennis"})).json()

    r = await mf.client.post(
        mf.url("/blocks"),
        json={
            "court_id": court["id"],
            "starts_local": "2027-03-10T08:00",
            "ends_local": "2027-03-10T10:30",
            "reason": "Resurfacing",
        },
    )
    assert r.status_code == 201, r.text
    block = r.json()
    assert block["starts_at"] == "2027-03-10T14:00:00Z"  # CST = UTC-6
    assert block["starts_local"] == "2027-03-10T08:00"

    # After the DST change the offset is -5; the API handles it.
    r = await mf.client.post(
        mf.url("/blocks"),
        json={"starts_local": "2027-03-20T08:00", "ends_local": "2027-03-20T09:00",
              "reason": "All courts"},
    )  # fmt: skip
    assert r.json()["starts_at"] == "2027-03-20T13:00:00Z"
    assert r.json()["court_id"] is None

    # 02:30 doesn't exist on 2027-03-14 in Chicago.
    r = await mf.client.post(
        mf.url("/blocks"),
        json={
            "starts_local": "2027-03-14T02:30",
            "ends_local": "2027-03-14T04:00",
            "reason": "Gap",
        },
    )
    assert r.status_code == 400 and r.json()["error"]["code"] == "nonexistent_local_time"

    for bad in (
        {"starts_local": "2027-03-10T10:00", "ends_local": "2027-03-10T09:00"},
        {"starts_local": "2027-03-10T10:00Z", "ends_local": "2027-03-10T11:00Z"},
        {"starts_local": "2027-03-10T10:00", "ends_local": "2027-05-10T11:00"},
    ):
        r = await mf.client.post(mf.url("/blocks"), json={**bad, "reason": "Nope"})
        assert r.status_code == 422, bad
    r = await mf.client.post(
        mf.url("/blocks"),
        json={
            "starts_local": "2027-02-01T08:00",
            "ends_local": "2027-02-01T09:00",
            "reason": "Old",
        },
    )
    assert r.status_code == 400 and r.json()["error"]["code"] == "block_in_past"

    listed = (await mf.client.get(mf.url("/blocks"))).json()
    assert [b["reason"] for b in listed] == ["Resurfacing", "All courts"]
    frozen_clock.advance(timedelta(days=15))
    await login(mf.client, mf.manager)
    assert [b["reason"] for b in (await mf.client.get(mf.url("/blocks"))).json()] == ["All courts"]
    assert (await mf.client.delete(mf.url(f"/blocks/{block['id']}"))).status_code == 204
