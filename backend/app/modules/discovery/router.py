"""Public (no sign-in needed) search, facility pages and availability."""

from __future__ import annotations

from datetime import date
from typing import Literal

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.catalog import SPORTS
from app.core.config import Settings, get_settings
from app.core.db import get_session
from app.core.deps import Principal, get_optional_principal
from app.core.errors import BadRequest
from app.core.ratelimit import Limit, client_ip, enforce
from app.core.validators import parse_hhmm
from app.modules.bookings import service as bookings
from app.modules.bookings.schemas import AvailabilityOut
from app.modules.discovery import service
from app.modules.discovery.schemas import PublicFacilityOut, SearchPage
from app.modules.facilities.service import get_listed_facility

router = APIRouter(prefix="/public/facilities", tags=["search & availability"])

SEARCH_LIMIT = Limit("public_search", 120, 60)
Sport = Literal[SPORTS]  # type: ignore[valid-type]


def _minute(value: str | None, field: str) -> int | None:
    if value is None:
        return None
    try:
        return parse_hhmm(value)
    except ValueError as exc:
        raise BadRequest(str(exc), code="invalid_time", details={"field": field}) from exc


@router.get("", response_model=SearchPage)
async def search_facilities(
    request: Request,
    sport: Sport | None = None,
    lat: float | None = Query(default=None, ge=-90, le=90),
    lng: float | None = Query(default=None, ge=-180, le=180),
    radius_miles: float = Query(default=25, gt=0, le=100),
    q: str | None = Query(default=None, max_length=100, description="Name, city or ZIP"),
    date: date | None = None,
    time_from: str | None = Query(default=None, description='Facility-local "HH:MM"'),
    time_to: str | None = Query(default=None, description='Facility-local "HH:MM", exclusive'),
    max_price_minor: int | None = Query(default=None, ge=0, description="Per slot"),
    limit: int = Query(default=20, ge=1, le=50),
    offset: int = Query(default=0, ge=0, le=1000),
    session: AsyncSession = Depends(get_session),
    settings: Settings = Depends(get_settings),
) -> SearchPage:
    """Find bookable facilities by sport, place (name/city/ZIP text, or a point and radius),
    and, with a `date`, by open slots in a time window under a price."""
    enforce(SEARCH_LIMIT, client_ip(request))
    if (lat is None) != (lng is None):
        raise BadRequest("Give both lat and lng, or neither.", code="invalid_location")
    start, end = _minute(time_from, "time_from"), _minute(time_to, "time_to")
    if date is None and (start is not None or end is not None or max_price_minor is not None):
        raise BadRequest("Pick a date to filter by time or price.", code="date_required")
    if start is not None and end is not None and start >= end:
        raise BadRequest("The start time must be before the end time.", code="invalid_time")
    return await service.search(
        session,
        settings,
        service.SearchQuery(
            sport=sport,
            lat=lat,
            lng=lng,
            radius_miles=radius_miles,
            text=q.strip() if q and q.strip() else None,
            day=date,
            time_from=start,
            time_to=end,
            max_price_minor=max_price_minor,
            limit=limit,
            offset=offset,
        ),
    )


@router.get("/{slug}", response_model=PublicFacilityOut)
async def public_facility(
    slug: str,
    session: AsyncSession = Depends(get_session),
    settings: Settings = Depends(get_settings),
) -> PublicFacilityOut:
    facility = await get_listed_facility(session, slug)
    return await service.public_facility(session, settings, facility)


@router.get("/{slug}/availability", response_model=AvailabilityOut)
async def availability(
    slug: str,
    request: Request,
    date: date | None = None,
    sport: Sport | None = None,
    principal: Principal | None = Depends(get_optional_principal),
    session: AsyncSession = Depends(get_session),
    settings: Settings = Depends(get_settings),
) -> AvailabilityOut:
    """Every court's slots for one facility-local day (default today): open, held, booked,
    blocked or past, with server-calculated prices."""
    enforce(SEARCH_LIMIT, client_ip(request))
    facility = await get_listed_facility(session, slug)
    return await bookings.public_availability(
        session,
        settings,
        facility,
        date or bookings.local_today(facility),
        sport=sport,
        viewer_id=principal.id if principal else None,
    )
