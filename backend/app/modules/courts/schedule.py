"""Pure schedule logic: turn opening hours into bookable slots. No database access.

Slots are generated in real (UTC) time from each open interval's start, so on a DST change
day a 06:00-22:00 interval yields exactly 16 hours of slots and every slot is truly
`slot_minutes` long. Phase 3 availability reuses this.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from itertools import pairwise

from app.core.tz import local_to_utc


@dataclass(frozen=True)
class Interval:
    open_minute: int
    close_minute: int


@dataclass(frozen=True)
class Slot:
    start: datetime  # UTC
    end: datetime  # UTC


@dataclass(frozen=True)
class Block:
    court_id: uuid.UUID | None  # None = every court
    start: datetime
    end: datetime


@dataclass(frozen=True)
class ClosureSpan:
    start_date: date
    end_date: date
    reason: str


def validate_intervals(intervals: Sequence[Interval]) -> str | None:
    """Return an error message if intervals overlap or are malformed, else None."""
    ordered = sorted(intervals, key=lambda i: i.open_minute)
    for iv in ordered:
        if not (0 <= iv.open_minute < iv.close_minute <= 1440):
            return "Each opening time must be before its closing time, within the day."
    for a, b in pairwise(ordered):
        if b.open_minute < a.close_minute:
            return "Opening hours on the same day can't overlap."
    return None


def day_slots(day: date, tz: str, intervals: Iterable[Interval], slot_minutes: int) -> list[Slot]:
    """All slots of length `slot_minutes` that fit inside the day's open intervals."""
    length = timedelta(minutes=slot_minutes)
    slots: list[Slot] = []
    for iv in sorted(intervals, key=lambda i: i.open_minute):
        t = local_to_utc(day, iv.open_minute, tz)
        limit = local_to_utc(day, iv.close_minute, tz)
        while t + length <= limit:
            slots.append(Slot(t, t + length))
            t += length
    return slots


def closure_for(day: date, closures: Iterable[ClosureSpan]) -> ClosureSpan | None:
    for c in closures:
        if c.start_date <= day <= c.end_date:
            return c
    return None


def blocking(slot: Slot, court_id: uuid.UUID, blocks: Iterable[Block]) -> Block | None:
    """The first maintenance block that overlaps the slot on this court, if any."""
    for b in blocks:
        if (
            (b.court_id is None or b.court_id == court_id)
            and b.start < slot.end
            and slot.start < b.end
        ):
            return b
    return None
