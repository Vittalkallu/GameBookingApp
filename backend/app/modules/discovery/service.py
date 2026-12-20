"""Public discovery: search listed facilities, view one, and see its availability.

Distance uses PostgreSQL's built-in `cube` + `earthdistance` extensions (no PostGIS). With a
date, each candidate's real availability is computed (same engine as booking) so results only
show facilities with a matching open slot. That is fine at single-city scale; a materialised
"open slots" table would be the next step if candidate counts grow large.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime, timedelta

from sqlalchemy import Float, cast, exists, func, null, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.errors import AppError
from app.core.tz import minute_of_day, to_local
from app.modules.bookings import service as bookings
from app.modules.bookings.availability import SlotStatus, load_day
from app.modules.bookings.schemas import PolicyTier
from app.modules.courts import service as courts
from app.modules.courts.models import Court
from app.modules.discovery.schemas import (
    NextSlotOut,
    PublicClosureOut,
    PublicCourtOut,
    PublicFacilityOut,
    SearchAvailabilityOut,
    SearchPage,
    SearchResultOut,
)
from app.modules.facilities import service as facilities
from app.modules.facilities.models import Facility
from app.modules.pricing import service as pricing

METERS_PER_MILE = 1609.344
MAX_CANDIDATES = 200  # facilities whose availability we compute for one dated search
NEXT_SLOTS = 6


@dataclass(frozen=True)
class SearchQuery:
    sport: str | None = None
    lat: float | None = None
    lng: float | None = None
    radius_miles: float = 25
    text: str | None = None
    day: date | None = None
    time_from: int | None = None  # facility-local minute of day, inclusive
    time_to: int | None = None  # exclusive
    max_price_minor: int | None = None
    limit: int = 20
    offset: int = 0


def _escape_like(value: str) -> str:
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


async def _day_availability(
    session: AsyncSession, settings: Settings, facility: Facility, q: SearchQuery
) -> SearchAvailabilityOut | None:
    """Matching open slots on q.day, or None if there are none (or the day isn't bookable)."""
    if q.day is None:  # pragma: no cover - caller checks
        return None
    try:
        bookings.check_bookable_day(facility, q.day, settings)
    except AppError:
        return None
    specs = await pricing.rule_specs(session, facility.id)
    ctx = await load_day(session, facility, q.day, specs=specs)
    by_start: dict[datetime, list[int]] = defaultdict(list)
    labels: dict[datetime, str] = {}
    total = 0
    for court in await courts.list_courts(session, facility.id):
        if not court.is_active or (q.sport and court.sport != q.sport):
            continue
        for s in ctx.slots(court):
            if s.status != SlotStatus.OPEN or s.price_minor is None:
                continue
            minute = minute_of_day(to_local(s.slot.start, facility.timezone))
            if q.time_from is not None and minute < q.time_from:
                continue
            if q.time_to is not None and minute >= q.time_to:
                continue
            if q.max_price_minor is not None and s.price_minor > q.max_price_minor:
                continue
            total += 1
            by_start[s.slot.start].append(s.price_minor)
            labels[s.slot.start] = f"{minute // 60:02d}:{minute % 60:02d}"
    if not total:
        return None
    ordered = sorted(by_start)
    return SearchAvailabilityOut(
        date=q.day,
        open_slots=total,
        from_price_minor=min(min(p) for p in by_start.values()),
        next_slots=[
            NextSlotOut(
                start=k,
                start_local=labels[k],
                price_minor=min(by_start[k]),
                courts_open=len(by_start[k]),
            )
            for k in ordered[:NEXT_SLOTS]
        ],
    )


async def search(session: AsyncSession, settings: Settings, q: SearchQuery) -> SearchPage:
    court_filter = [Court.facility_id == Facility.id, Court.is_active, Court.archived_at.is_(None)]
    if q.sport:
        court_filter.append(Court.sport == q.sport)
    conds = [facilities.listed_clause(), exists().where(*court_filter)]
    distance = None
    if q.lat is not None and q.lng is not None:
        distance = cast(
            func.earth_distance(
                func.ll_to_earth(Facility.latitude, Facility.longitude),
                func.ll_to_earth(q.lat, q.lng),
            ),
            Float,
        )
        conds += [Facility.latitude.is_not(None), distance <= q.radius_miles * METERS_PER_MILE]
    if q.text:
        like = f"%{_escape_like(q.text.strip())}%"
        conds.append(
            or_(
                Facility.name.ilike(like, escape="\\"),
                Facility.city.ilike(like, escape="\\"),
                Facility.postal_code.ilike(like, escape="\\"),
            )
        )
    order = [distance.asc()] if distance is not None else []
    order += [Facility.name.asc(), Facility.id.asc()]
    stmt = select(Facility, distance if distance is not None else null()).where(*conds)

    page: list[tuple[Facility, float | None, SearchAvailabilityOut | None]]
    if q.day is None:
        total = await session.scalar(select(func.count()).select_from(Facility).where(*conds))
        rows = (await session.execute(stmt.order_by(*order).limit(q.limit).offset(q.offset))).all()
        page = [(f, d, None) for f, d in rows]
    else:
        rows = (await session.execute(stmt.order_by(*order).limit(MAX_CANDIDATES))).all()
        matched: list[tuple[Facility, float | None, SearchAvailabilityOut | None]] = []
        for f, d in rows:
            avail = await _day_availability(session, settings, f, q)
            if avail is not None:
                matched.append((f, d, avail))
        total = len(matched)
        page = matched[q.offset : q.offset + q.limit]

    ids = [f.id for f, _, _ in page]
    sports = await courts.sports_by_facility(session, ids)
    covers = await facilities.cover_photos(session, ids)
    items = [
        SearchResultOut(
            id=f.id,
            slug=f.slug,
            name=f.name,
            city=f.city,
            state=f.state,
            latitude=f.latitude,
            longitude=f.longitude,
            distance_miles=round(d / METERS_PER_MILE, 1) if d is not None else None,
            sports=sports.get(f.id, []),
            amenities=sorted(f.amenities),
            cover_photo_url=(
                facilities.photo_url(settings, covers[f.id].storage_key) if f.id in covers else None
            ),
            cover_photo_caption=covers[f.id].caption if f.id in covers else None,
            currency=f.currency,
            availability=avail,
        )
        for f, d, avail in page
    ]
    return SearchPage(items=items, total=total or 0, limit=q.limit, offset=q.offset)


async def public_facility(
    session: AsyncSession, settings: Settings, facility: Facility
) -> PublicFacilityOut:
    today = bookings.local_today(facility)
    live = [c for c in await courts.list_courts(session, facility.id) if c.is_active]
    closures = await courts.closures_between(
        session, facility.id, today, today + timedelta(days=60)
    )
    return PublicFacilityOut(
        id=facility.id,
        slug=facility.slug,
        name=facility.name,
        description=facility.description,
        phone=facility.phone,
        contact_email=facility.contact_email,
        website=facility.website,
        address_line1=facility.address_line1,
        address_line2=facility.address_line2,
        city=facility.city,
        state=facility.state,
        postal_code=facility.postal_code,
        latitude=facility.latitude,
        longitude=facility.longitude,
        amenities=sorted(facility.amenities),
        sports=sorted({c.sport for c in live}),
        photos=[
            facilities.photo_out(settings, p)
            for p in await facilities.list_photos(session, facility.id)
        ],
        timezone=facility.timezone,
        currency=facility.currency,
        courts=[
            PublicCourtOut(
                id=c.id,
                name=c.name,
                sport=c.sport,
                indoor=c.indoor,
                surface=c.surface,
                slot_minutes=c.slot_minutes or facility.default_slot_minutes,
            )
            for c in live
        ],
        hours=courts.hours_out(await courts.hours_by_weekday(session, facility.id)),
        closures=[
            PublicClosureOut(start_date=c.start_date, end_date=c.end_date, reason=c.reason)
            for c in closures
        ],
        cancellation_policy=[PolicyTier(**t) for t in facility.cancellation_policy],
        today=today,
        last_bookable_date=today + timedelta(days=settings.booking_horizon_days),
        hold_minutes=settings.hold_minutes,
    )
