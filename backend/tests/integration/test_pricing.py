"""Price rules API and the price calendar preview."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.clock import FrozenClock
from app.modules.audit.models import AuditLog
from app.modules.facilities.models import FacilityRole
from tests.conftest import API, ManagedFacility, login

PEAK = {
    "kind": "time_window",
    "label": "Peak",
    "rate_minor": 3000,
    "start_time": "17:00",
    "end_time": "21:00",
    "days_of_week": [4, 0, 1, 2, 3, 3],
}


async def first_court(mf: ManagedFacility) -> str:
    courts = (await mf.client.get(mf.url("/courts"))).json()
    return str(courts[0]["id"])


async def test_rule_crud_and_audit(managed_facility, db: AsyncSession) -> None:
    mf: ManagedFacility = await managed_facility(ready=True)
    r = await mf.client.post(mf.url("/price-rules"), json=PEAK)
    assert r.status_code == 201, r.text
    rule = r.json()
    assert rule["days_of_week"] == [0, 1, 2, 3, 4]  # sorted, de-duplicated
    assert (rule["start_time"], rule["end_time"]) == ("17:00", "21:00")

    r = await mf.client.put(
        mf.url(f"/price-rules/{rule['id']}"), json={**PEAK, "rate_minor": 3200, "label": "Prime"}
    )
    assert r.json()["rate_minor"] == 3200 and r.json()["label"] == "Prime"
    assert len((await mf.client.get(mf.url("/price-rules"))).json()) == 1
    assert (await mf.client.delete(mf.url(f"/price-rules/{rule['id']}"))).status_code == 204
    assert (await mf.client.get(mf.url("/price-rules"))).json() == []

    logs = (
        await db.scalars(
            select(AuditLog)
            .where(AuditLog.entity_type == "price_rule")
            .order_by(AuditLog.created_at)
        )
    ).all()
    assert [e.action for e in logs] == [
        "pricing.rule_created", "pricing.rule_updated", "pricing.rule_deleted",
    ]  # fmt: skip
    assert logs[1].before["rate_minor"] == 3000 and logs[1].after["rate_minor"] == 3200  # type: ignore[index]
    assert logs[2].before["label"] == "Prime"  # type: ignore[index]


@pytest.mark.parametrize(
    "body",
    [
        {"kind": "date", "label": "Holiday", "rate_minor": 1},
        {"kind": "date", "label": "X", "rate_minor": 1, "on_date": "2027-07-04",
         "day_type": "weekend"},
        {"kind": "time_window", "label": "X", "rate_minor": 1},
        {"kind": "time_window", "label": "X", "rate_minor": 1, "start_time": "21:00",
         "end_time": "17:00"},
        {"kind": "time_window", "label": "X", "rate_minor": 1, "start_time": "17:00"},
        {"kind": "time_window", "label": "X", "rate_minor": 1, "start_time": "17:00",
         "end_time": "18:00", "days_of_week": [7]},
        {"kind": "day_type", "label": "X", "rate_minor": 1},
        {"kind": "day_type", "label": "X", "rate_minor": 1, "day_type": "weekend",
         "start_time": "08:00", "end_time": "09:00"},
        {"kind": "day_type", "label": "X", "rate_minor": -5, "day_type": "weekend"},
        {"kind": "day_type", "label": "X", "rate_minor": 5, "day_type": "weekend", "priority": 101},
        {"kind": "day_type", "label": "", "rate_minor": 5, "day_type": "weekend"},
        {"kind": "day_type", "label": "X", "rate_minor": 5, "day_type": "weekend", "price": 1},
    ],
)  # fmt: skip
async def test_rule_validation(managed_facility, body: dict[str, Any]) -> None:
    mf: ManagedFacility = await managed_facility()
    r = await mf.client.post(mf.url("/price-rules"), json=body)
    assert r.status_code == 422, (body, r.text)


async def test_price_calendar_applies_precedence(
    managed_facility, frozen_clock: FrozenClock
) -> None:
    # Wednesday 2027-06-02, 09:00 in New York.
    frozen_clock.set(datetime(2027, 6, 2, 13, tzinfo=UTC))
    mf: ManagedFacility = await managed_facility(ready=True)  # 06:00-22:00 daily, $20/h default
    court_id = await first_court(mf)
    await mf.client.patch(mf.url(f"/courts/{court_id}"), json={"hourly_rate_minor": 2200})
    for body in (
        PEAK,
        {"kind": "day_type", "label": "Weekend", "rate_minor": 2500, "day_type": "weekend"},
        {"kind": "date", "label": "Holiday", "rate_minor": 4000, "on_date": "2027-06-03"},
        {"kind": "day_type", "label": "Court weekday", "rate_minor": 2100, "day_type": "weekday",
         "court_id": court_id},
    ):  # fmt: skip
        assert (await mf.client.post(mf.url("/price-rules"), json=body)).status_code == 201
    await mf.client.post(
        mf.url("/closures"),
        json={"start_date": "2027-06-04", "end_date": "2027-06-04", "reason": "Event"},
    )
    await mf.client.post(
        mf.url("/blocks"),
        json={"court_id": court_id, "starts_local": "2027-06-02T12:30",
              "ends_local": "2027-06-02T13:15", "reason": "Repair"},
    )  # fmt: skip

    r = await mf.client.get(mf.url("/price-calendar"), params={"court_id": court_id, "days": 4})
    assert r.status_code == 200, r.text
    cal = r.json()
    assert (cal["currency"], cal["timezone"], cal["slot_minutes"]) == (
        "USD",
        "America/New_York",
        60,
    )
    wed, thu, fri, sat = cal["days"]
    assert (wed["date"], wed["weekday"]) == ("2027-06-02", 2)

    def by_time(day: dict[str, Any]) -> dict[str, dict[str, Any]]:
        return {s["start_local"]: s for s in day["slots"]}

    w = by_time(wed)
    assert len(w) == 16 and w["06:00"]["end_local"] == "07:00"
    assert (w["10:00"]["price_minor"], w["10:00"]["tier"]) == (2100, "day_type")  # court weekday
    assert (w["17:00"]["price_minor"], w["17:00"]["label"]) == (3000, "Peak")  # window > day type
    assert w["21:00"]["tier"] == "day_type"  # window end is exclusive
    assert [t for t, s in w.items() if s["blocked"]] == ["12:00", "13:00"]
    assert w["10:00"]["start"] == "2027-06-02T14:00:00Z"
    assert {s["price_minor"] for s in thu["slots"]} == {4000}  # date beats everything
    assert fri["closed_reason"] == "Event" and fri["slots"] == []
    s = by_time(sat)
    assert s["10:00"]["price_minor"] == 2500  # weekend rule
    assert s["18:00"]["price_minor"] == 2500  # peak is Mon-Fri only


async def test_calendar_slot_length_and_rounding(
    managed_facility, frozen_clock: FrozenClock
) -> None:
    frozen_clock.set(datetime(2027, 6, 2, 13, tzinfo=UTC))
    mf: ManagedFacility = await managed_facility(ready=True)
    court_id = await first_court(mf)
    await mf.client.patch(
        mf.url(f"/courts/{court_id}"), json={"slot_minutes": 90, "hourly_rate_minor": 1999}
    )
    cal = (
        await mf.client.get(mf.url("/price-calendar"), params={"court_id": court_id, "days": 1})
    ).json()
    assert cal["slot_minutes"] == 90
    slots = cal["days"][0]["slots"]
    assert [x["start_local"] for x in slots][:3] == ["06:00", "07:30", "09:00"]
    assert len(slots) == 10  # 16 hours / 1.5 = 10 whole slots
    assert slots[0]["price_minor"] == 2999  # 1999 * 90 / 60 = 2998.5 -> 2999


async def test_unpriced_slots_are_reported(managed_facility, frozen_clock: FrozenClock) -> None:
    frozen_clock.set(datetime(2027, 6, 2, 13, tzinfo=UTC))
    mf: ManagedFacility = await managed_facility(ready=True)
    await mf.client.patch(mf.url(), json={"default_hourly_rate_minor": None})
    court_id = await first_court(mf)
    facility = (await mf.client.get(mf.url())).json()
    assert [i["code"] for i in facility["readiness"]] == ["pricing"]
    cal = (
        await mf.client.get(mf.url("/price-calendar"), params={"court_id": court_id, "days": 1})
    ).json()
    assert {s["price_minor"] for s in cal["days"][0]["slots"]} == {None}


async def test_calendar_limits(managed_facility) -> None:
    mf: ManagedFacility = await managed_facility(ready=True)
    court_id = await first_court(mf)
    r = await mf.client.get(mf.url("/price-calendar"), params={"court_id": court_id, "days": 15})
    assert r.status_code == 422


async def test_staff_have_no_pricing_access(
    client: AsyncClient, make_user, make_facility, add_member
) -> None:
    f = await make_facility(ready=True)
    f_id = f.id
    staff = await make_user()
    await add_member(f, staff.user, FacilityRole.STAFF)
    await login(client, staff)
    base = f"{API}/facilities/{f_id}"
    court_id = (await client.get(f"{base}/courts")).json()[0]["id"]
    assert (await client.get(f"{base}/price-rules")).status_code == 403
    assert (await client.post(f"{base}/price-rules", json=PEAK)).status_code == 403
    r = await client.get(f"{base}/price-calendar", params={"court_id": court_id})
    assert r.status_code == 403
