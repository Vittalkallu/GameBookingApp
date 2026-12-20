"""Pure booking logic: cancellation policy and slot states."""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime, timedelta

import pytest

from app.modules.bookings import policy
from app.modules.bookings.availability import SlotStatus, Taken, court_slots, end_label
from app.modules.bookings.models import BookingStatus
from app.modules.bookings.service import _ics_escape, new_reference
from app.modules.courts.models import Court
from app.modules.courts.schedule import Block, Interval
from app.modules.facilities.models import Facility

T0 = datetime(2027, 6, 2, 16, 0, tzinfo=UTC)  # 12:00 in New York (EDT)


# ------------------------------------------------------------------ policy


def test_normalise_sorts_and_validates() -> None:
    tiers = policy.normalise(
        [
            {"min_hours_before": 2, "refund_percent": 50},
            {"min_hours_before": 24, "refund_percent": 100},
        ]
    )
    assert [t["min_hours_before"] for t in tiers] == [24, 2]
    assert policy.normalise([]) == []
    with pytest.raises(ValueError, match="bigger refund"):
        policy.normalise(
            [
                {"min_hours_before": 24, "refund_percent": 50},
                {"min_hours_before": 2, "refund_percent": 80},
            ]
        )
    with pytest.raises(ValueError, match="different notice"):
        policy.normalise(
            [
                {"min_hours_before": 24, "refund_percent": 50},
                {"min_hours_before": 24, "refund_percent": 40},
            ]
        )
    with pytest.raises(ValueError, match="at most"):
        policy.normalise([{"min_hours_before": h, "refund_percent": 0} for h in range(6)])


@pytest.mark.parametrize(
    ("hours_before", "expected"),
    [(48, 100), (24, 100), (23.99, 50), (2, 50), (1.5, 0), (0, 0), (-1, 0)],
)
def test_refund_percent_tiers(hours_before: float, expected: int) -> None:
    tiers = [
        {"min_hours_before": 24, "refund_percent": 100},
        {"min_hours_before": 2, "refund_percent": 50},
    ]
    now = T0 - timedelta(hours=hours_before)
    assert policy.refund_percent(tiers, starts_at=T0, now=now) == expected


def test_refund_amount_rounds_half_up_in_integers() -> None:
    assert policy.refund_amount(2400, 100) == 2400
    assert policy.refund_amount(2400, 50) == 1200
    assert policy.refund_amount(1999, 50) == 1000  # 999.5 -> 1000
    assert policy.refund_amount(1999, 0) == 0
    assert policy.refund_percent([], starts_at=T0, now=T0 - timedelta(days=9)) == 0


# ------------------------------------------------------------------ slot states


def _facility() -> Facility:
    return Facility(
        id=uuid.uuid4(),
        name="F",
        slug="f",
        timezone="America/New_York",
        default_slot_minutes=60,
        default_hourly_rate_minor=2000,
        currency="USD",
    )


def _court(f: Facility) -> Court:
    return Court(id=uuid.uuid4(), facility_id=f.id, name="C1", sport="pickleball")


def test_court_slots_statuses() -> None:
    f = _facility()
    c = _court(f)
    day = date(2027, 6, 2)
    # Open 10:00-15:00 local = 14:00-19:00 UTC; now is 12:00 local.
    other = uuid.uuid4()
    taken = [
        Taken(uuid.uuid4(), c.id, other, T0 + timedelta(hours=1), T0 + timedelta(hours=2),
              BookingStatus.CONFIRMED),
        Taken(uuid.uuid4(), c.id, other, T0 + timedelta(hours=2), T0 + timedelta(hours=3),
              BookingStatus.HELD),
        # Another court's booking doesn't matter.
        Taken(uuid.uuid4(), uuid.uuid4(), other, T0, T0 + timedelta(hours=1),
              BookingStatus.CONFIRMED),
    ]  # fmt: skip
    blocks = [Block(None, T0 + timedelta(hours=1, minutes=59), T0 + timedelta(hours=2))]
    states = court_slots(
        facility=f,
        court=c,
        day=day,
        intervals=[Interval(600, 900)],
        closed=False,
        blocks=blocks,
        taken=taken,
        specs=[],
        now=T0,
    )
    assert [s.status for s in states] == [
        SlotStatus.PAST,  # 10:00
        SlotStatus.PAST,  # 11:00
        SlotStatus.PAST,  # 12:00 starts exactly now
        SlotStatus.BOOKED,  # 13:00 (a booking outranks the block overlapping it)
        SlotStatus.HELD,  # 14:00
    ]
    assert all(s.price_minor == 2000 for s in states)


def test_unpriced_slots_are_blocked_and_closed_days_empty() -> None:
    f = _facility()
    c = _court(f)
    f.default_hourly_rate_minor = None

    def run(closed: bool) -> list[SlotStatus]:
        states = court_slots(
            facility=f, court=c, day=date(2027, 6, 3), intervals=[Interval(600, 720)],
            closed=closed, blocks=[], taken=[], specs=[], now=T0,
        )  # fmt: skip
        return [s.status for s in states]

    assert run(False) == [SlotStatus.BLOCKED, SlotStatus.BLOCKED]
    assert run(True) == []


def test_end_label_midnight() -> None:
    a = datetime(2027, 6, 2, 23, 0, tzinfo=UTC)
    assert end_label(a, datetime(2027, 6, 3, 0, 0, tzinfo=UTC)) == "24:00"
    assert end_label(a, datetime(2027, 6, 2, 23, 30, tzinfo=UTC)) == "23:30"


def test_reference_and_ics_escape() -> None:
    ref = new_reference()
    assert ref.startswith("CB-") and len(ref) == 11
    assert not set(ref[3:]) & set("01ILOU")
    assert _ics_escape("A, B; C\\D\nE") == "A\\, B\\; C\\\\D\\nE"
