"""Holds, confirmation, cancellation, schedule guards and the facility's booking view."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.clock import FrozenClock
from app.modules.audit.models import AuditLog
from app.modules.bookings.models import Booking, BookingStatus
from app.modules.bookings.service import expire_holds
from app.modules.courts.models import Court, OpeningHours
from app.modules.facilities.models import Facility, FacilityRole, FacilityStatus
from tests.conftest import API, TERMS_VERSION, MadeUser, login

# Tuesday 2027-06-01 12:00 UTC = 08:00 in New York (EDT, UTC-4).
NOW = datetime(2027, 6, 1, 12, 0, tzinfo=UTC)
# Thursday 2027-06-03 10:00 New York.
SLOT = datetime(2027, 6, 3, 14, 0, tzinfo=UTC)


@dataclass
class Venue:
    facility_id: uuid.UUID
    slug: str
    court_id: uuid.UUID
    manager: MadeUser
    player: MadeUser
    client: AsyncClient  # signed in as the player

    def url(self, path: str = "") -> str:
        return f"{API}/facilities/{self.facility_id}{path}"


@pytest.fixture
async def venue(
    make_user, make_facility, client: AsyncClient, db: AsyncSession, frozen_clock: FrozenClock
) -> Venue:
    frozen_clock.set(NOW)
    mgr = await make_user(mfa=True)
    f = await make_facility(
        "Venue Courts", manager=mgr.user, ready=True, status=FacilityStatus.APPROVED
    )
    f_id, slug = f.id, f.slug
    court_id = await db.scalar(select(Court.id).where(Court.facility_id == f_id))
    assert court_id is not None
    player = await make_user()
    await login(client, player)
    return Venue(f_id, slug, court_id, mgr, player, client)


async def hold(
    c: AsyncClient, court_id: uuid.UUID, start: datetime = SLOT, n: int = 1
) -> dict[str, object]:
    r = await c.post(
        f"{API}/bookings/holds",
        json={"court_id": str(court_id), "start": start.isoformat(), "slot_count": n},
    )
    return {**r.json(), "http": r.status_code}


async def confirm(c: AsyncClient, booking_id: object) -> dict[str, object]:
    r = await c.post(
        f"{API}/bookings/{booking_id}/confirm", json={"accept_cancellation_policy": True}
    )
    return {**r.json(), "http": r.status_code}


async def availability(c: AsyncClient, slug: str, day: str = "2027-06-03") -> dict[str, str]:
    """start (UTC ISO) -> status for the first court, plus "mine:" markers."""
    r = await c.get(f"{API}/public/facilities/{slug}/availability", params={"date": day})
    assert r.status_code == 200, r.text
    out = {}
    for s in r.json()["courts"][0]["slots"]:
        key = datetime.fromisoformat(s["start"]).astimezone(UTC).strftime("%H:%M")
        out[key] = s["status"] + (":mine" if s["mine"] else "")
    return out


# ------------------------------------------------------------------ happy path


async def test_hold_then_confirm(venue: Venue, outbox, mailbox, db: AsyncSession) -> None:
    b = await hold(venue.client, venue.court_id, n=2)
    assert b["http"] == 201, b
    assert b["reference"].startswith("CB-")  # type: ignore[union-attr]
    assert b["price_minor"] == 4000 and b["currency"] == "USD"
    assert b["starts_local"] == "2027-06-03T10:00" and b["ends_local"] == "2027-06-03T12:00"
    assert [line["start_local"] for line in b["price_lines"]] == ["10:00", "11:00"]  # type: ignore[union-attr]
    assert b["hold_expires_at"] is not None and b["waiver_accepted"] is True
    assert b["cancellation_policy"] == [{"min_hours_before": 24, "refund_percent": 100}]

    # The holder sees it as theirs; everyone else sees it held.
    mine = await availability(venue.client, venue.slug)
    assert mine["14:00"] == "held:mine" and mine["15:00"] == "held:mine"
    assert mine["16:00"] == "open" and mine["13:00"] == "open"
    anon = AsyncClient(transport=venue.client._transport, base_url="https://testserver")
    assert (await availability(anon, venue.slug))["14:00"] == "held"

    done = await confirm(venue.client, b["id"])
    assert done["http"] == 200
    r = await venue.client.get(f"{API}/bookings/{b['id']}")
    body = r.json()
    assert body["status"] == "confirmed" and body["hold_expires_at"] is None
    assert body["can_cancel"] is True and body["refund_if_cancelled_minor"] == 4000
    assert (await availability(anon, venue.slug))["14:00"] == "booked"

    # Confirming twice is harmless (double-click, retry).
    assert (await confirm(venue.client, b["id"]))["http"] == 200

    await outbox.deliver()
    sent = [m for m in mailbox.sent if m.to == venue.player.email]
    assert len(sent) == 1
    assert "Booking confirmed" in sent[0].subject
    assert b["reference"] in sent[0].text and "$40.00" in sent[0].text
    assert "Thu, Jun 3, 2027, 10:00 AM to 12:00 PM" in sent[0].text

    r = await venue.client.get(f"{API}/bookings", params={"scope": "upcoming"})
    assert [i["id"] for i in r.json()["items"]] == [b["id"]]


async def test_price_is_snapshotted(venue: Venue, db: AsyncSession) -> None:
    b = await hold(venue.client, venue.court_id)
    await confirm(venue.client, b["id"])
    # The manager raises prices afterwards.
    mgr = AsyncClient(transport=venue.client._transport, base_url="https://testserver")
    r = await mgr.get(f"{API}/auth/csrf")
    mgr.headers["X-CSRF-Token"] = r.json()["csrf_token"]
    await login(mgr, venue.manager)
    r = await mgr.patch(venue.url(), json={"default_hourly_rate_minor": 9900})
    assert r.status_code == 200
    r = await venue.client.get(f"{API}/bookings/{b['id']}")
    assert r.json()["price_minor"] == 2000
    # New holds use the new price.
    b2 = await hold(venue.client, venue.court_id, SLOT + timedelta(hours=1))
    assert b2["price_minor"] == 9900


async def test_slot_rules(venue: Venue, db: AsyncSession) -> None:
    c, court = venue.client, venue.court_id
    # Not on a slot boundary.
    r = await hold(c, court, SLOT + timedelta(minutes=30))
    assert r["http"] == 400 and r["error"]["code"] == "invalid_slot"  # type: ignore[index]
    # Runs past closing (21:00 is the last slot of a 06:00-22:00 day).
    last = datetime(2027, 6, 4, 1, 0, tzinfo=UTC)  # 21:00 local
    r = await hold(c, court, last, n=2)
    assert r["error"]["code"] == "slots_not_consecutive"  # type: ignore[index]
    # Before opening.
    r = await hold(c, court, datetime(2027, 6, 3, 9, 0, tzinfo=UTC))  # 05:00 local
    assert r["error"]["code"] == "invalid_slot"  # type: ignore[index]
    # In the past / too far ahead.
    r = await hold(c, court, datetime(2027, 5, 31, 14, 0, tzinfo=UTC))
    assert r["error"]["code"] == "date_in_past"  # type: ignore[index]
    r = await hold(c, court, SLOT + timedelta(days=90))
    assert r["error"]["code"] == "date_too_far"  # type: ignore[index]
    # Today, but already started (08:00 local slot starts at NOW).
    r = await hold(c, court, NOW)
    assert r["http"] == 409 and r["error"]["code"] == "slot_unavailable"  # type: ignore[index]
    # More than 3 slots is a validation error.
    r = await hold(c, court, SLOT, n=4)
    assert r["http"] == 422
    # Unknown court.
    r = await hold(c, uuid.uuid4())
    assert r["http"] == 404

    # A split day: 06:00-12:00 and 14:00-22:00 local on Thursday.
    f_id = venue.facility_id
    await db.execute(
        OpeningHours.__table__.delete().where(  # type: ignore[attr-defined]
            OpeningHours.facility_id == f_id, OpeningHours.weekday == 3
        )
    )
    db.add_all(
        [
            OpeningHours(facility_id=f_id, weekday=3, open_minute=360, close_minute=720),
            OpeningHours(facility_id=f_id, weekday=3, open_minute=840, close_minute=1320),
        ]
    )
    await db.commit()
    r = await hold(c, court, datetime(2027, 6, 3, 15, 0, tzinfo=UTC), n=2)  # 11:00 + 12:00
    assert r["error"]["code"] == "slots_not_consecutive"  # type: ignore[index]


async def test_one_slot_one_booking(venue: Venue, make_user, new_client) -> None:
    first = await hold(venue.client, venue.court_id, n=2)
    assert first["http"] == 201
    other = await new_client()
    await login(other, await make_user())
    # Overlapping the second hour of the first hold.
    r = await hold(other, venue.court_id, SLOT + timedelta(hours=1))
    assert r["http"] == 409 and r["error"]["code"] == "slot_unavailable"  # type: ignore[index]
    assert "booking that time right now" in r["error"]["message"]  # type: ignore[index]
    # Right after it is fine (half-open ranges).
    r = await hold(other, venue.court_id, SLOT + timedelta(hours=2))
    assert r["http"] == 201


async def test_too_many_holds(venue: Venue) -> None:
    for i in range(3):
        assert (await hold(venue.client, venue.court_id, SLOT + timedelta(hours=i)))["http"] == 201
    r = await hold(venue.client, venue.court_id, SLOT + timedelta(hours=3))
    assert r["http"] == 409 and r["error"]["code"] == "too_many_holds"  # type: ignore[index]


# ------------------------------------------------------------------ holds running out


async def test_expired_hold_frees_the_slot(
    venue: Venue, make_user, new_client, frozen_clock: FrozenClock, db: AsyncSession
) -> None:
    b = await hold(venue.client, venue.court_id)
    frozen_clock.advance(timedelta(minutes=10, seconds=1))
    await login(venue.client, venue.player)
    assert (await availability(venue.client, venue.slug))["14:00"] == "open"
    # Someone else takes it (the stale hold is expired on the spot, no sweep needed).
    other = await new_client()
    await login(other, await make_user())
    taken = await hold(other, venue.court_id)
    assert taken["http"] == 201
    # Paying late for a slot someone else now has fails cleanly.
    r = await confirm(venue.client, b["id"])
    assert r["http"] == 409 and r["error"]["code"] == "hold_expired"  # type: ignore[index]
    row = await db.get(Booking, uuid.UUID(str(b["id"])))
    assert row is not None and row.status == BookingStatus.EXPIRED


async def test_expired_hold_can_still_confirm_if_free(
    venue: Venue, frozen_clock: FrozenClock
) -> None:
    b = await hold(venue.client, venue.court_id)
    frozen_clock.advance(timedelta(minutes=30))
    await login(venue.client, venue.player)
    r = await confirm(venue.client, b["id"])
    assert r["http"] == 200, r
    got = await venue.client.get(f"{API}/bookings/{b['id']}")
    assert got.json()["status"] == "confirmed"


async def test_sweep_job_expires_holds(
    venue: Venue, frozen_clock: FrozenClock, sessionmaker, db: AsyncSession
) -> None:
    b = await hold(venue.client, venue.court_id)
    assert await expire_holds(sessionmaker) == 0
    frozen_clock.advance(timedelta(minutes=11))
    assert await expire_holds(sessionmaker) == 1
    assert await expire_holds(sessionmaker) == 0  # idempotent
    row = await db.scalar(select(Booking).where(Booking.id == uuid.UUID(str(b["id"]))))
    await db.refresh(row)
    assert row is not None and row.status == BookingStatus.EXPIRED


async def test_release(venue: Venue) -> None:
    b = await hold(venue.client, venue.court_id)
    r = await venue.client.post(f"{API}/bookings/{b['id']}/release")
    assert r.status_code == 204
    assert (await availability(venue.client, venue.slug))["14:00"] == "open"
    assert (await venue.client.post(f"{API}/bookings/{b['id']}/release")).status_code == 204
    r = await venue.client.post(
        f"{API}/bookings/{b['id']}/confirm", json={"accept_cancellation_policy": True}
    )
    assert r.status_code == 409 and r.json()["error"]["code"] == "not_confirmable"


# ------------------------------------------------------------------ who may book


async def test_waiver_needed_before_confirming(venue: Venue, make_user, new_client) -> None:
    newbie = await make_user(accept_legal=False)
    c = await new_client()
    await login(c, newbie)
    r = await hold(c, venue.court_id)
    assert r["http"] == 403 and r["error"]["code"] == "legal_pending"  # type: ignore[index]
    for kind in ("terms", "privacy"):
        r2 = await c.post(
            f"{API}/me/legal-acceptances", json={"kind": kind, "version": TERMS_VERSION}
        )
        assert r2.status_code == 200, r2.text
    b = await hold(c, venue.court_id)
    assert b["http"] == 201 and b["waiver_accepted"] is False
    r = await confirm(c, b["id"])
    assert r["http"] == 409 and r["error"]["code"] == "waiver_required"  # type: ignore[index]
    version = r["error"]["details"]["version"]  # type: ignore[index]
    await c.post(f"{API}/me/legal-acceptances", json={"kind": "waiver", "version": version})
    assert (await confirm(c, b["id"]))["http"] == 200


async def test_must_accept_policy_and_be_signed_in(venue: Venue, new_client) -> None:
    b = await hold(venue.client, venue.court_id)
    r = await venue.client.post(f"{API}/bookings/{b['id']}/confirm", json={})
    assert r.status_code == 422
    anon = await new_client()
    assert (await anon.post(f"{API}/bookings/holds", json={})).status_code == 401


async def test_players_cannot_see_each_others_bookings(venue: Venue, make_user, new_client) -> None:
    b = await hold(venue.client, venue.court_id)
    await confirm(venue.client, b["id"])
    other = await new_client()
    await login(other, await make_user())
    for method, path in [
        ("GET", ""), ("POST", "/confirm"), ("POST", "/release"), ("POST", "/cancel"),
        ("GET", "/calendar.ics"),
    ]:  # fmt: skip
        r = await other.request(
            method, f"{API}/bookings/{b['id']}{path}", json={"accept_cancellation_policy": True}
        )
        assert r.status_code == 404, (method, path)
    assert (await other.get(f"{API}/bookings")).json()["total"] == 0


async def test_unlisted_facilities_are_invisible(
    venue: Venue, make_facility, make_user, db: AsyncSession
) -> None:
    draft = await make_facility("Draft Place", ready=True)
    draft_slug, draft_id = draft.slug, draft.id
    draft_court = await db.scalar(select(Court.id).where(Court.facility_id == draft_id))
    assert (await venue.client.get(f"{API}/public/facilities/{draft_slug}")).status_code == 404
    r = await venue.client.get(f"{API}/public/facilities/{draft_slug}/availability")
    assert r.status_code == 404
    assert (await hold(venue.client, draft_court))["http"] == 404  # type: ignore[arg-type]


async def test_suspension_hides_facility_but_keeps_bookings(venue: Venue, db: AsyncSession) -> None:
    b = await hold(venue.client, venue.court_id)
    await confirm(venue.client, b["id"])
    pending = await hold(venue.client, venue.court_id, SLOT + timedelta(hours=3))
    f = await db.get(Facility, venue.facility_id)
    assert f is not None
    f.status = FacilityStatus.SUSPENDED
    await db.commit()
    assert (await venue.client.get(f"{API}/public/facilities/{venue.slug}")).status_code == 404
    r = await confirm(venue.client, pending["id"])
    assert r["http"] == 409 and r["error"]["code"] == "not_bookable"  # type: ignore[index]
    r = await venue.client.get(f"{API}/bookings/{b['id']}")
    assert r.json()["status"] == "confirmed"


# ------------------------------------------------------------------ cancellation


async def test_player_cancellation_follows_policy_at_booking_time(
    venue: Venue, frozen_clock: FrozenClock, outbox, mailbox, db: AsyncSession, client
) -> None:
    mgr = await _manager_client(venue)
    r = await mgr.put(
        venue.url("/cancellation-policy"),
        json={"tiers": [{"min_hours_before": 2, "refund_percent": 50},
                        {"min_hours_before": 24, "refund_percent": 100}]},
    )  # fmt: skip
    assert r.status_code == 200
    assert [t["min_hours_before"] for t in r.json()["tiers"]] == [24, 2]

    b = await hold(venue.client, venue.court_id)
    await confirm(venue.client, b["id"])
    # The policy gets stricter later: this booking keeps the terms it was made under.
    r = await mgr.put(venue.url("/cancellation-policy"), json={"tiers": []})
    assert r.status_code == 200 and r.json()["tiers"] == []

    frozen_clock.set(SLOT - timedelta(hours=5))  # 5 h notice -> 50 %
    await login(venue.client, venue.player)
    got = (await venue.client.get(f"{API}/bookings/{b['id']}")).json()
    assert got["refund_if_cancelled_percent"] == 50 and got["refund_if_cancelled_minor"] == 1000
    r = await venue.client.post(f"{API}/bookings/{b['id']}/cancel")
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "cancelled" and body["refund_due_minor"] == 1000
    assert body["cancelled_by_facility"] is False and body["can_cancel"] is False
    assert (await availability(venue.client, venue.slug))["14:00"] == "open"
    # Can't cancel twice.
    assert (await venue.client.post(f"{API}/bookings/{b['id']}/cancel")).status_code == 409

    entry = await db.scalar(select(AuditLog).where(AuditLog.action == "booking.cancelled"))
    assert entry is not None and entry.after == {
        "status": "cancelled", "refund_percent": 50, "refund_due_minor": 1000,
    }  # fmt: skip
    assert await db.scalar(
        select(AuditLog.id).where(AuditLog.action == "policy.cancellation_changed")
    )
    await outbox.deliver()
    assert any("Refund due" in m.text and "$10.00" in m.text for m in mailbox.sent)

    r = await venue.client.get(f"{API}/bookings", params={"scope": "history"})
    assert [i["id"] for i in r.json()["items"]] == [b["id"]]


async def test_cannot_cancel_after_start(venue: Venue, frozen_clock: FrozenClock) -> None:
    b = await hold(venue.client, venue.court_id)
    await confirm(venue.client, b["id"])
    frozen_clock.set(SLOT + timedelta(minutes=1))
    await login(venue.client, venue.player)
    r = await venue.client.post(f"{API}/bookings/{b['id']}/cancel")
    assert r.status_code == 409 and r.json()["error"]["code"] == "not_cancellable"


async def test_policy_validation(venue: Venue) -> None:
    mgr = await _manager_client(venue)
    r = await mgr.put(
        venue.url("/cancellation-policy"),
        json={"tiers": [{"min_hours_before": 24, "refund_percent": 10},
                        {"min_hours_before": 2, "refund_percent": 90}]},
    )  # fmt: skip
    assert r.status_code == 422


async def test_facility_cancels_with_full_refund(
    venue: Venue, outbox, mailbox, db: AsyncSession, add_member, make_user, new_client
) -> None:
    b = await hold(venue.client, venue.court_id, n=2)
    await confirm(venue.client, b["id"])
    mgr = await _manager_client(venue)

    # Staff see the schedule (with names) but no prices, and can't cancel.
    staff = await make_user()
    facility = await db.get(Facility, venue.facility_id)
    assert facility is not None
    await add_member(facility, staff.user, FacilityRole.STAFF)
    staff_client = await new_client()
    await login(staff_client, staff)
    r = await staff_client.get(venue.url("/bookings"), params={"date": "2027-06-03"})
    assert r.status_code == 200
    booking = next(x for x in r.json()["bookings"] if x["id"] == b["id"])
    assert booking["player_name"] == "Test User" and booking["price_minor"] is None
    slots = r.json()["courts"][0]["slots"]
    assert [s["status"] for s in slots if s["booking_id"] == b["id"]] == ["booked", "booked"]
    r = await staff_client.post(
        venue.url(f"/bookings/{b['id']}/cancel"), json={"reason": "Roof leak"}
    )
    assert r.status_code == 403

    r = await mgr.get(venue.url("/bookings"), params={"date": "2027-06-03"})
    assert next(x for x in r.json()["bookings"] if x["id"] == b["id"])["price_minor"] == 4000

    r = await mgr.post(venue.url(f"/bookings/{b['id']}/cancel"), json={"reason": "Roof leak"})
    assert r.status_code == 200, r.text
    row = next(x for x in r.json()["bookings"] if x["id"] == b["id"])
    assert row["status"] == "cancelled" and row["refund_due_minor"] == 4000
    assert row["cancelled_by_facility"] is True and row["cancel_reason"] == "Roof leak"
    assert all(s["status"] == "open" for s in r.json()["courts"][0]["slots"][4:6])

    entry = await db.scalar(
        select(AuditLog).where(AuditLog.action == "booking.cancelled_by_facility")
    )
    assert entry is not None and entry.after["refund_due_minor"] == 4000  # type: ignore[index]
    await outbox.deliver()
    msg = next(m for m in mailbox.sent if "cancelled your booking" in m.subject)
    assert msg.to == venue.player.email and "Roof leak" in msg.text and "$40.00" in msg.text


# ------------------------------------------------------------------ schedule changes


async def test_schedule_changes_cannot_strand_bookings(venue: Venue) -> None:
    b = await hold(venue.client, venue.court_id)
    mgr = await _manager_client(venue)
    # Even a live hold protects its slot.
    r = await mgr.post(
        venue.url("/blocks"),
        json={"court_id": str(venue.court_id), "starts_local": "2027-06-03T09:30",
              "ends_local": "2027-06-03T10:30", "reason": "Resurfacing"},
    )  # fmt: skip
    assert r.status_code == 409 and r.json()["error"]["code"] == "bookings_in_the_way"
    assert r.json()["error"]["details"]["references"] == [b["reference"]]
    # Facility-wide block, closure and archiving are refused too.
    r = await mgr.post(
        venue.url("/blocks"),
        json={"starts_local": "2027-06-03T08:00", "ends_local": "2027-06-03T18:00",
              "reason": "Event"},
    )  # fmt: skip
    assert r.status_code == 409
    r = await mgr.post(
        venue.url("/closures"),
        json={"start_date": "2027-06-03", "end_date": "2027-06-03", "reason": "Holiday"},
    )
    assert r.status_code == 409
    r = await mgr.delete(venue.url(f"/courts/{venue.court_id}"))
    assert r.status_code == 409
    # Next to the booking is fine.
    r = await mgr.post(
        venue.url("/blocks"),
        json={"court_id": str(venue.court_id), "starts_local": "2027-06-03T11:00",
              "ends_local": "2027-06-03T12:00", "reason": "Resurfacing"},
    )  # fmt: skip
    assert r.status_code == 201
    assert (await availability(venue.client, venue.slug))["15:00"] == "blocked"
    r = await mgr.post(
        venue.url("/closures"),
        json={"start_date": "2027-06-04", "end_date": "2027-06-04", "reason": "Holiday"},
    )
    assert r.status_code == 201
    # Once released, the way is clear.
    await venue.client.post(f"{API}/bookings/{b['id']}/release")
    r = await mgr.post(
        venue.url("/closures"),
        json={"start_date": "2027-06-03", "end_date": "2027-06-03", "reason": "Holiday"},
    )
    assert r.status_code == 201
    r = await venue.client.get(
        f"{API}/public/facilities/{venue.slug}/availability", params={"date": "2027-06-03"}
    )
    assert r.json()["closed_reason"] == "Holiday" and r.json()["courts"][0]["slots"] == []


# ------------------------------------------------------------------ daylight saving


async def test_fall_back_day_has_two_one_oclocks(
    venue: Venue, db: AsyncSession, frozen_clock: FrozenClock
) -> None:
    """Sun 2027-11-07, New York falls back at 02:00: open 24 h means 25 one-hour slots, and
    the two 01:00 slots are different instants that can be booked separately."""
    frozen_clock.set(datetime(2027, 11, 5, 12, tzinfo=UTC))
    await login(venue.client, venue.player)
    f_id = venue.facility_id
    await db.execute(
        OpeningHours.__table__.update()  # type: ignore[attr-defined]
        .where(OpeningHours.facility_id == f_id, OpeningHours.weekday == 6)
        .values(open_minute=0, close_minute=1440)
    )
    await db.commit()
    r = await venue.client.get(
        f"{API}/public/facilities/{venue.slug}/availability", params={"date": "2027-11-07"}
    )
    slots = r.json()["courts"][0]["slots"]
    assert len(slots) == 25
    assert [s["start_local"] for s in slots[:4]] == ["00:00", "01:00", "01:00", "02:00"]
    first, second = (datetime.fromisoformat(s["start"]) for s in slots[1:3])
    assert second - first == timedelta(hours=1)
    a = await hold(venue.client, venue.court_id, first)
    b = await hold(venue.client, venue.court_id, second)
    assert a["http"] == 201 and b["http"] == 201
    assert a["starts_local"] == b["starts_local"] == "2027-11-07T01:00"
    assert a["starts_at"] != b["starts_at"]


# ------------------------------------------------------------------ extras


async def test_calendar_invite(venue: Venue) -> None:
    b = await hold(venue.client, venue.court_id)
    r = await venue.client.get(f"{API}/bookings/{b['id']}/calendar.ics")
    assert r.status_code == 409  # not confirmed yet
    await confirm(venue.client, b["id"])
    r = await venue.client.get(f"{API}/bookings/{b['id']}/calendar.ics")
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/calendar")
    assert "DTSTART:20270603T140000Z\r\n" in r.text
    assert "DTEND:20270603T150000Z\r\n" in r.text
    assert "SUMMARY:Court 1 at Venue Courts" in r.text
    assert "LOCATION:100 Main St\\, Austin\\, TX 78701" in r.text


async def test_account_deletion_and_export(venue: Venue) -> None:
    b = await hold(venue.client, venue.court_id)
    await confirm(venue.client, b["id"])
    r = await venue.client.get(f"{API}/me/export")
    assert [x["reference"] for x in r.json()["bookings"]] == [b["reference"]]
    r = await venue.client.request(
        "DELETE", f"{API}/me", json={"password": venue.player.password, "confirm": "DELETE"}
    )
    assert r.status_code == 409 and r.json()["error"]["code"] == "upcoming_bookings"
    await venue.client.post(f"{API}/bookings/{b['id']}/cancel")
    r = await venue.client.request(
        "DELETE", f"{API}/me", json={"password": venue.player.password, "confirm": "DELETE"}
    )
    assert r.status_code == 204


async def test_public_facility_page(venue: Venue) -> None:
    r = await venue.client.get(f"{API}/public/facilities/{venue.slug}")
    assert r.status_code == 200
    body = r.json()
    assert body["name"] == "Venue Courts" and body["sports"] == ["pickleball"]
    assert body["today"] == "2027-06-01" and body["last_bookable_date"] == "2027-07-31"
    assert body["courts"][0]["slot_minutes"] == 60
    assert body["cancellation_policy"] == [{"min_hours_before": 24, "refund_percent": 100}]
    assert "readiness" not in body and "status" not in body
    r = await venue.client.get(f"{API}/public/facilities/{venue.slug}/availability")
    assert r.json()["date"] == "2027-06-01"  # facility-local today by default
    statuses = [s["status"] for s in r.json()["courts"][0]["slots"]]
    assert statuses[:3] == ["past", "past", "past"]  # 06:00, 07:00, 08:00 (now)
    assert statuses[3] == "open"


async def _manager_client(venue: Venue) -> AsyncClient:
    mgr = AsyncClient(transport=venue.client._transport, base_url="https://testserver")
    r = await mgr.get(f"{API}/auth/csrf")
    mgr.headers["X-CSRF-Token"] = r.json()["csrf_token"]
    await login(mgr, venue.manager)
    return mgr
