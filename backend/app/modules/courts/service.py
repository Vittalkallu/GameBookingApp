"""Courts, opening hours, closures and maintenance blocks."""

from __future__ import annotations

import uuid
from collections import defaultdict
from datetime import date, datetime, timedelta

from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.clock import utcnow
from app.core.errors import BadRequest, Conflict, NotFound
from app.core.tz import (
    format_minute,
    local_to_utc,
    naive_local_to_utc,
    to_local,
    wall_time_exists,
)
from app.core.validators import parse_hhmm
from app.modules.audit.service import record as audit
from app.modules.bookings import queries as bookings
from app.modules.courts.models import Closure, Court, MaintenanceBlock, OpeningHours
from app.modules.courts.schedule import Block, ClosureSpan, Interval, validate_intervals
from app.modules.courts.schemas import (
    BlockIn,
    BlockOut,
    ClosureIn,
    CourtIn,
    CourtOut,
    CourtUpdateIn,
    HoursDay,
    HoursInterval,
    WeeklyHoursIn,
    WeeklyHoursOut,
)
from app.modules.facilities.models import Facility

MAX_COURTS_PER_FACILITY = 100


# ------------------------------------------------------------------ courts


def court_out(court: Court, facility: Facility) -> CourtOut:
    return CourtOut(
        id=court.id,
        name=court.name,
        sport=court.sport,
        indoor=court.indoor,
        surface=court.surface,
        slot_minutes=court.slot_minutes,
        effective_slot_minutes=court.slot_minutes or facility.default_slot_minutes,
        hourly_rate_minor=court.hourly_rate_minor,
        is_active=court.is_active,
        sort_order=court.sort_order,
        archived=court.archived_at is not None,
    )


async def list_courts(
    session: AsyncSession, facility_id: uuid.UUID, *, include_archived: bool = False
) -> list[Court]:
    stmt = select(Court).where(Court.facility_id == facility_id)
    if not include_archived:
        stmt = stmt.where(Court.archived_at.is_(None))
    return list((await session.scalars(stmt.order_by(Court.sort_order, Court.name))).all())


async def get_court(
    session: AsyncSession, facility_id: uuid.UUID, court_id: uuid.UUID, *, live: bool = True
) -> Court:
    """A court of this facility. Another facility's court is a 404, like a missing one."""
    court = await session.get(Court, court_id)
    if court is None or court.facility_id != facility_id or (live and court.archived_at):
        raise NotFound("Court not found.")
    return court


async def find_court(session: AsyncSession, court_id: uuid.UUID) -> Court | None:
    """A live court by id, whatever its facility (callers check the facility themselves)."""
    court = await session.get(Court, court_id)
    return None if court is None or court.archived_at is not None else court


async def active_sports(session: AsyncSession, facility_id: uuid.UUID) -> list[str]:
    rows = await session.scalars(
        select(Court.sport)
        .where(Court.facility_id == facility_id, Court.is_active, Court.archived_at.is_(None))
        .distinct()
        .order_by(Court.sport)
    )
    return list(rows.all())


async def sports_by_facility(
    session: AsyncSession, facility_ids: list[uuid.UUID]
) -> dict[uuid.UUID, list[str]]:
    """Sports offered (active, live courts) for each facility."""
    out: dict[uuid.UUID, list[str]] = defaultdict(list)
    if not facility_ids:
        return out
    rows = await session.execute(
        select(Court.facility_id, Court.sport)
        .where(Court.facility_id.in_(facility_ids), Court.is_active, Court.archived_at.is_(None))
        .distinct()
        .order_by(Court.facility_id, Court.sport)
    )
    for fid, sport in rows.all():
        out[fid].append(sport)
    return out


async def court_counts(
    session: AsyncSession, facility_ids: list[uuid.UUID]
) -> dict[uuid.UUID, int]:
    if not facility_ids:
        return {}
    rows = await session.execute(
        select(Court.facility_id, func.count())
        .where(Court.facility_id.in_(facility_ids), Court.archived_at.is_(None))
        .group_by(Court.facility_id)
    )
    return {row[0]: row[1] for row in rows.all()}


def _name_taken() -> Conflict:
    return Conflict("Another court already has that name.", code="court_name_taken")


async def _check_name_free(
    session: AsyncSession, facility_id: uuid.UUID, name: str, exclude: uuid.UUID | None = None
) -> None:
    stmt = select(func.count()).where(
        Court.facility_id == facility_id,
        Court.archived_at.is_(None),
        func.lower(Court.name) == name.lower(),
    )
    if exclude is not None:
        stmt = stmt.where(Court.id != exclude)
    if await session.scalar(stmt):
        raise _name_taken()


async def create_court(
    session: AsyncSession, facility: Facility, data: CourtIn, actor_id: uuid.UUID
) -> Court:
    count = (await court_counts(session, [facility.id])).get(facility.id, 0)
    if count >= MAX_COURTS_PER_FACILITY:
        raise Conflict(
            f"A facility can have up to {MAX_COURTS_PER_FACILITY} courts.", code="court_limit"
        )
    await _check_name_free(session, facility.id, data.name)
    court = Court(facility_id=facility.id, **data.model_dump())
    session.add(court)
    try:
        await session.flush()
    except IntegrityError as exc:
        raise _name_taken() from exc
    await audit(
        session,
        actor_id=actor_id,
        action="court.created",
        entity_type="court",
        entity_id=court.id,
        facility_id=facility.id,
        after={
            "name": court.name,
            "sport": court.sport,
            "hourly_rate_minor": court.hourly_rate_minor,
        },
    )
    return court


async def update_court(
    session: AsyncSession, court: Court, data: CourtUpdateIn, actor_id: uuid.UUID
) -> None:
    changes = {
        k: v for k, v in data.model_dump(exclude_unset=True).items() if getattr(court, k) != v
    }
    if not changes:
        return
    if "name" in changes:
        await _check_name_free(session, court.facility_id, changes["name"], exclude=court.id)
    before = {k: getattr(court, k) for k in changes}
    for key, value in changes.items():
        setattr(court, key, value)
    try:
        await session.flush()
    except IntegrityError as exc:
        raise _name_taken() from exc
    action = "pricing.court_rate_changed" if "hourly_rate_minor" in changes else "court.updated"
    await audit(
        session,
        actor_id=actor_id,
        action=action,
        entity_type="court",
        entity_id=court.id,
        facility_id=court.facility_id,
        before=before,
        after=changes,
    )


async def archive_court(session: AsyncSession, court: Court, actor_id: uuid.UUID) -> None:
    await bookings.ensure_no_bookings(
        session, court.facility_id, start=utcnow(), court_id=court.id, action="archive this court"
    )
    court.archived_at = utcnow()
    court.is_active = False
    await audit(
        session,
        actor_id=actor_id,
        action="court.archived",
        entity_type="court",
        entity_id=court.id,
        facility_id=court.facility_id,
    )


# ------------------------------------------------------------------ opening hours


async def hours_by_weekday(
    session: AsyncSession, facility_id: uuid.UUID
) -> dict[int, list[Interval]]:
    rows = await session.scalars(
        select(OpeningHours)
        .where(OpeningHours.facility_id == facility_id)
        .order_by(OpeningHours.weekday, OpeningHours.open_minute)
    )
    out: dict[int, list[Interval]] = defaultdict(list)
    for r in rows.all():
        out[r.weekday].append(Interval(r.open_minute, r.close_minute))
    return out


def hours_out(by_day: dict[int, list[Interval]]) -> WeeklyHoursOut:
    return WeeklyHoursOut(
        days=[
            HoursDay(
                weekday=d,
                intervals=[
                    HoursInterval(
                        open=format_minute(i.open_minute), close=format_minute(i.close_minute)
                    )
                    for i in by_day.get(d, [])
                ],
            )
            for d in range(7)
        ]
    )


async def set_hours(
    session: AsyncSession, facility_id: uuid.UUID, data: WeeklyHoursIn, actor_id: uuid.UUID
) -> dict[int, list[Interval]]:
    """Replace the weekly hours for the days given (days left out keep their hours)."""
    parsed: dict[int, list[Interval]] = {}
    for day in data.days:
        intervals = [Interval(parse_hhmm(i.open), parse_hhmm(i.close)) for i in day.intervals]
        error = validate_intervals(intervals)
        if error:
            raise BadRequest(error, code="invalid_hours", details={"weekday": day.weekday})
        parsed[day.weekday] = intervals
    before = await hours_by_weekday(session, facility_id)
    await session.execute(
        delete(OpeningHours).where(
            OpeningHours.facility_id == facility_id, OpeningHours.weekday.in_(list(parsed))
        )
    )
    for weekday, intervals in parsed.items():
        for iv in intervals:
            session.add(
                OpeningHours(
                    facility_id=facility_id,
                    weekday=weekday,
                    open_minute=iv.open_minute,
                    close_minute=iv.close_minute,
                )
            )
    await session.flush()
    after = await hours_by_weekday(session, facility_id)
    await audit(
        session,
        actor_id=actor_id,
        action="schedule.hours_changed",
        entity_type="facility",
        entity_id=facility_id,
        facility_id=facility_id,
        before=_hours_json(before),
        after=_hours_json(after),
    )
    return after


def _hours_json(by_day: dict[int, list[Interval]]) -> dict[str, list[list[int]]]:
    return {str(d): [[i.open_minute, i.close_minute] for i in ivs] for d, ivs in by_day.items()}


# ------------------------------------------------------------------ closures


def local_today(facility: Facility) -> date:
    return to_local(utcnow(), facility.timezone).date()


async def list_closures(
    session: AsyncSession, facility: Facility, *, include_past: bool = False
) -> list[Closure]:
    stmt = select(Closure).where(Closure.facility_id == facility.id)
    if not include_past:
        stmt = stmt.where(Closure.end_date >= local_today(facility))
    return list((await session.scalars(stmt.order_by(Closure.start_date))).all())


async def closures_between(
    session: AsyncSession, facility_id: uuid.UUID, start: date, end: date
) -> list[ClosureSpan]:
    rows = await session.scalars(
        select(Closure).where(
            Closure.facility_id == facility_id,
            Closure.start_date <= end,
            Closure.end_date >= start,
        )
    )
    return [ClosureSpan(c.start_date, c.end_date, c.reason) for c in rows.all()]


async def add_closure(
    session: AsyncSession, facility: Facility, data: ClosureIn, actor_id: uuid.UUID
) -> Closure:
    if data.end_date < local_today(facility):
        raise BadRequest("That closure is entirely in the past.", code="closure_in_past")
    await bookings.ensure_no_bookings(
        session,
        facility.id,
        start=max(local_to_utc(data.start_date, 0, facility.timezone), utcnow()),
        end=local_to_utc(data.end_date, 1440, facility.timezone),
        action="close on those dates",
    )
    closure = Closure(facility_id=facility.id, **data.model_dump())
    session.add(closure)
    await session.flush()
    await audit(
        session,
        actor_id=actor_id,
        action="schedule.closure_added",
        entity_type="closure",
        entity_id=closure.id,
        facility_id=facility.id,
        after={"start_date": data.start_date.isoformat(), "end_date": data.end_date.isoformat()},
    )
    return closure


async def delete_closure(
    session: AsyncSession, facility_id: uuid.UUID, closure_id: uuid.UUID, actor_id: uuid.UUID
) -> None:
    closure = await session.get(Closure, closure_id)
    if closure is None or closure.facility_id != facility_id:
        raise NotFound("Closure not found.")
    await session.delete(closure)
    await audit(
        session,
        actor_id=actor_id,
        action="schedule.closure_removed",
        entity_type="closure",
        entity_id=closure_id,
        facility_id=facility_id,
    )


# ------------------------------------------------------------------ maintenance blocks


def _local_str(value: datetime, tz: str) -> str:
    return to_local(value, tz).strftime("%Y-%m-%dT%H:%M")


def block_out(block: MaintenanceBlock, tz: str) -> BlockOut:
    return BlockOut(
        id=block.id,
        court_id=block.court_id,
        starts_at=block.starts_at,
        ends_at=block.ends_at,
        starts_local=_local_str(block.starts_at, tz),
        ends_local=_local_str(block.ends_at, tz),
        reason=block.reason,
    )


async def list_blocks(
    session: AsyncSession, facility_id: uuid.UUID, *, include_past: bool = False
) -> list[MaintenanceBlock]:
    stmt = select(MaintenanceBlock).where(MaintenanceBlock.facility_id == facility_id)
    if not include_past:
        stmt = stmt.where(MaintenanceBlock.ends_at > utcnow())
    return list((await session.scalars(stmt.order_by(MaintenanceBlock.starts_at))).all())


async def blocks_between(
    session: AsyncSession, facility_id: uuid.UUID, start: datetime, end: datetime
) -> list[Block]:
    rows = await session.scalars(
        select(MaintenanceBlock).where(
            MaintenanceBlock.facility_id == facility_id,
            MaintenanceBlock.starts_at < end,
            MaintenanceBlock.ends_at > start,
        )
    )
    return [Block(b.court_id, b.starts_at, b.ends_at) for b in rows.all()]


async def add_block(
    session: AsyncSession, facility: Facility, data: BlockIn, actor_id: uuid.UUID
) -> MaintenanceBlock:
    if data.court_id is not None:
        await get_court(session, facility.id, data.court_id)
    for value in (data.starts_local, data.ends_local):
        if not wall_time_exists(value, facility.timezone):
            raise BadRequest(
                f"{value:%H:%M} doesn't exist on {value:%b %-d} because clocks change for "
                "daylight saving. Pick another time.",
                code="nonexistent_local_time",
            )
    starts = naive_local_to_utc(data.starts_local, facility.timezone)
    ends = naive_local_to_utc(data.ends_local, facility.timezone)
    if ends <= utcnow():
        raise BadRequest("That block is entirely in the past.", code="block_in_past")
    if ends - starts > timedelta(days=31):  # pragma: no cover - schema already checks
        raise BadRequest("A maintenance block can be at most 31 days.")
    await bookings.ensure_no_bookings(
        session,
        facility.id,
        start=starts,
        end=ends,
        court_id=data.court_id,
        action="block that time",
    )
    block = MaintenanceBlock(
        facility_id=facility.id,
        court_id=data.court_id,
        starts_at=starts,
        ends_at=ends,
        reason=data.reason,
        created_by=actor_id,
    )
    session.add(block)
    await session.flush()
    await audit(
        session,
        actor_id=actor_id,
        action="schedule.block_added",
        entity_type="court_block",
        entity_id=block.id,
        facility_id=facility.id,
        after={
            "court_id": str(data.court_id) if data.court_id else None,
            "starts_at": starts.isoformat(),
            "ends_at": ends.isoformat(),
        },
    )
    return block


async def delete_block(
    session: AsyncSession, facility_id: uuid.UUID, block_id: uuid.UUID, actor_id: uuid.UUID
) -> None:
    block = await session.get(MaintenanceBlock, block_id)
    if block is None or block.facility_id != facility_id:
        raise NotFound("Maintenance block not found.")
    await session.delete(block)
    await audit(
        session,
        actor_id=actor_id,
        action="schedule.block_removed",
        entity_type="court_block",
        entity_id=block_id,
        facility_id=facility_id,
    )
