"""Slot generation, including daylight-saving days."""

# Naive datetimes here are facility-local wall-clock times on purpose.
# ruff: noqa: DTZ001

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime, timedelta

from app.core.tz import local_to_utc, naive_local_to_utc, to_local, wall_time_exists
from app.modules.courts.schedule import (
    Block,
    ClosureSpan,
    Interval,
    Slot,
    blocking,
    closure_for,
    day_slots,
    validate_intervals,
)

NY = "America/New_York"
SPRING_FORWARD = date(2027, 3, 14)  # 02:00 -> 03:00
FALL_BACK = date(2027, 11, 7)  # 02:00 -> 01:00


def test_regular_day_slots_are_local_and_back_to_back() -> None:
    day = date(2027, 6, 1)
    slots = day_slots(day, NY, [Interval(6 * 60, 10 * 60)], 60)
    assert [to_local(s.start, NY).hour for s in slots] == [6, 7, 8, 9]
    assert all(s.end - s.start == timedelta(hours=1) for s in slots)
    assert slots[0].start == datetime(2027, 6, 1, 10, tzinfo=UTC)  # EDT = UTC-4


def test_slots_that_do_not_fit_are_dropped() -> None:
    slots = day_slots(date(2027, 6, 1), NY, [Interval(6 * 60, 8 * 60 + 30)], 90)
    assert len(slots) == 1  # 06:00-07:30; 07:30-09:00 would overrun 08:30


def test_split_intervals() -> None:
    slots = day_slots(
        date(2027, 6, 1), NY, [Interval(14 * 60, 16 * 60), Interval(6 * 60, 8 * 60)], 30
    )
    assert [to_local(s.start, NY).strftime("%H:%M") for s in slots] == [
        "06:00", "06:30", "07:00", "07:30", "14:00", "14:30", "15:00", "15:30",
    ]  # fmt: skip


def test_dst_days_have_true_length_slots() -> None:
    whole_day = [Interval(0, 1440)]
    assert len(day_slots(SPRING_FORWARD, NY, whole_day, 60)) == 23
    assert len(day_slots(FALL_BACK, NY, whole_day, 60)) == 25
    # Daytime hours are unaffected: 06:00-22:00 local is 16 one-hour slots either way.
    for day in (SPRING_FORWARD, FALL_BACK):
        slots = day_slots(day, NY, [Interval(360, 1320)], 60)
        assert len(slots) == 16
        assert to_local(slots[0].start, NY).hour == 6
        assert to_local(slots[-1].end, NY).hour == 22


def test_local_to_utc_end_of_day_and_gap() -> None:
    assert local_to_utc(date(2027, 6, 1), 1440, NY) == datetime(2027, 6, 2, 4, tzinfo=UTC)
    # 02:30 doesn't exist on spring-forward day; it maps to 03:30 EDT (shifted by the gap).
    assert to_local(local_to_utc(SPRING_FORWARD, 150, NY), NY).hour == 3
    assert not wall_time_exists(datetime(2027, 3, 14, 2, 30), NY)
    assert wall_time_exists(datetime(2027, 3, 14, 3, 30), NY)
    utc = datetime(2027, 1, 5, 14, tzinfo=UTC)
    assert naive_local_to_utc(datetime(2027, 1, 5, 9), NY) == utc


def test_validate_intervals() -> None:
    assert validate_intervals([Interval(360, 720), Interval(720, 1320)]) is None
    assert validate_intervals([Interval(360, 800), Interval(720, 1320)]) is not None
    assert validate_intervals([Interval(600, 600)]) is not None


def test_closures_and_blocks() -> None:
    closures = [ClosureSpan(date(2027, 12, 24), date(2027, 12, 26), "Holidays")]
    assert closure_for(date(2027, 12, 25), closures) is not None
    assert closure_for(date(2027, 12, 27), closures) is None

    court, other = uuid.uuid4(), uuid.uuid4()
    t = datetime(2027, 6, 1, 12, tzinfo=UTC)
    slot = Slot(t, t + timedelta(hours=1))
    touching = Block(court, t + timedelta(hours=1), t + timedelta(hours=2))
    assert blocking(slot, court, [touching]) is None  # end-exclusive
    assert blocking(slot, court, [Block(other, t, t + timedelta(hours=1))]) is None
    assert blocking(slot, court, [Block(None, t, t + timedelta(minutes=1))]) is not None
