"""What every slot of a day looks like: open, held, booked, blocked or past, with its price.

`court_slots` is pure (no database). It reuses the Phase 2 slot generator
(`courts.schedule.day_slots`) and pricing (`pricing.service.quote_with`), so the grid players
book from is exactly the one managers previewed. `load_day` gathers the inputs for one
facility-local date.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import date, datetime
from enum import StrEnum

from sqlalchemy import ColumnElement, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.clock import utcnow
from app.core.tz import format_minute, local_to_utc, minute_of_day, to_local
from app.modules.bookings.models import ACTIVE_STATUSES, Booking, BookingStatus
from app.modules.courts import service as courts
from app.modules.courts.models import Court
from app.modules.courts.schedule import Block, ClosureSpan, Interval, Slot, blocking, day_slots
from app.modules.facilities.models import Facility
from app.modules.pricing import service as pricing
from app.modules.pricing.engine import RuleSpec
from app.modules.pricing.service import Quote


class SlotStatus(StrEnum):
    OPEN = "open"
    HELD = "held"  # someone is checking out
    BOOKED = "booked"
    BLOCKED = "blocked"  # maintenance, or nothing prices it
    PAST = "past"


@dataclass(frozen=True)
class Taken:
    """An active booking interval (a live hold or a confirmed booking)."""

    booking_id: uuid.UUID
    court_id: uuid.UUID
    user_id: uuid.UUID
    start: datetime
    end: datetime
    status: BookingStatus


@dataclass(frozen=True)
class SlotState:
    slot: Slot
    status: SlotStatus
    taken: Taken | None
    quote: Quote | None

    @property
    def price_minor(self) -> int | None:
        return self.quote.price_minor if self.quote else None


def slot_minutes_for(facility: Facility, court: Court) -> int:
    return court.slot_minutes or facility.default_slot_minutes


def court_slots(
    *,
    facility: Facility,
    court: Court,
    day: date,
    intervals: list[Interval],
    closed: bool,
    blocks: list[Block],
    taken: list[Taken],
    specs: list[RuleSpec],
    now: datetime,
) -> list[SlotState]:
    if closed:
        return []
    minutes = slot_minutes_for(facility, court)
    mine = [t for t in taken if t.court_id == court.id]
    out: list[SlotState] = []
    for slot in day_slots(day, facility.timezone, intervals, minutes):
        quote = pricing.quote_with(
            facility=facility, court=court, specs=specs, start=slot.start, minutes=minutes
        )
        hit = next((t for t in mine if t.start < slot.end and slot.start < t.end), None)
        if hit is not None:
            status = SlotStatus.HELD if hit.status == BookingStatus.HELD else SlotStatus.BOOKED
        elif blocking(slot, court.id, blocks) is not None or quote is None:
            status = SlotStatus.BLOCKED
        elif slot.start <= now:
            status = SlotStatus.PAST
        else:
            status = SlotStatus.OPEN
        out.append(SlotState(slot, status, hit, quote))
    return out


def end_label(local_start: datetime, local_end: datetime) -> str:
    """A slot ending at the next local midnight reads "24:00", not "00:00"."""
    if local_end.date() != local_start.date() and minute_of_day(local_end) == 0:
        return "24:00"
    return format_minute(minute_of_day(local_end))


def local_hhmm(value: datetime, tz: str) -> str:
    return format_minute(minute_of_day(to_local(value, tz)))


# ------------------------------------------------------------------ loading


@dataclass
class DayContext:
    facility: Facility
    day: date
    start: datetime  # UTC instant of local midnight
    end: datetime  # UTC instant of the next local midnight
    intervals: list[Interval]
    closure: ClosureSpan | None
    blocks: list[Block]
    taken: list[Taken]
    specs: list[RuleSpec]
    now: datetime

    def slots(self, court: Court) -> list[SlotState]:
        return court_slots(
            facility=self.facility,
            court=court,
            day=self.day,
            intervals=self.intervals,
            closed=self.closure is not None,
            blocks=self.blocks,
            taken=self.taken,
            specs=self.specs,
            now=self.now,
        )


def active_clause(now: datetime) -> ColumnElement[bool]:
    """Bookings that occupy their slot right now: confirmed, or held and not yet expired."""
    return or_(
        Booking.status == BookingStatus.CONFIRMED,
        (Booking.status == BookingStatus.HELD) & (Booking.hold_expires_at > now),
    )


async def taken_between(
    session: AsyncSession,
    facility_id: uuid.UUID,
    start: datetime,
    end: datetime,
    *,
    now: datetime,
    exclude: uuid.UUID | None = None,
) -> list[Taken]:
    stmt = select(Booking).where(
        Booking.facility_id == facility_id,
        Booking.status.in_(ACTIVE_STATUSES),
        active_clause(now),
        Booking.starts_at < end,
        Booking.ends_at > start,
    )
    if exclude is not None:
        stmt = stmt.where(Booking.id != exclude)
    rows = (await session.scalars(stmt)).all()
    return [Taken(b.id, b.court_id, b.user_id, b.starts_at, b.ends_at, b.status) for b in rows]


async def load_day(
    session: AsyncSession,
    facility: Facility,
    day: date,
    *,
    specs: list[RuleSpec] | None = None,
    exclude_booking: uuid.UUID | None = None,
) -> DayContext:
    tz = facility.timezone
    start, end = local_to_utc(day, 0, tz), local_to_utc(day, 1440, tz)
    now = utcnow()
    hours = await courts.hours_by_weekday(session, facility.id)
    closures = await courts.closures_between(session, facility.id, day, day)
    return DayContext(
        facility=facility,
        day=day,
        start=start,
        end=end,
        intervals=hours.get(day.weekday(), []),
        closure=closures[0] if closures else None,
        blocks=await courts.blocks_between(session, facility.id, start, end),
        taken=await taken_between(
            session, facility.id, start, end, now=now, exclude=exclude_booking
        ),
        specs=specs if specs is not None else await pricing.rule_specs(session, facility.id),
        now=now,
    )
