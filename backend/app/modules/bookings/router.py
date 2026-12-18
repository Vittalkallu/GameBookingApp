"""Booking routes: players' holds and bookings, and the facility's booking schedule."""

from __future__ import annotations

import uuid
from datetime import date

from fastapi import APIRouter, Depends, Query, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.core.db import get_session
from app.core.deps import FacilityAccess, Principal, require_facility_role, require_user
from app.core.ratelimit import Limit, enforce
from app.core.tz import to_local
from app.modules.bookings import service
from app.modules.bookings.schemas import (
    BookingOut,
    BookingPage,
    CancellationPolicy,
    ConfirmIn,
    FacilityCancelIn,
    FacilityScheduleOut,
    HoldIn,
    PolicyTier,
    Scope,
)
from app.modules.facilities import service as facilities
from app.modules.facilities.models import FacilityRole

router = APIRouter(prefix="/bookings", tags=["bookings"])
facility_router = APIRouter(prefix="/facilities/{facility_id}", tags=["facility bookings"])

HOLD_LIMIT = Limit("booking_hold", 30, 3600)

member = require_facility_role()
manager_write = require_facility_role(FacilityRole.MANAGER, writable=True)


# ------------------------------------------------------------------ players


@router.post("/holds", response_model=BookingOut, status_code=status.HTTP_201_CREATED)
async def create_hold(
    data: HoldIn,
    principal: Principal = Depends(require_user),
    session: AsyncSession = Depends(get_session),
    settings: Settings = Depends(get_settings),
) -> BookingOut:
    """Hold 1-3 back-to-back slots for `HOLD_MINUTES` while you check out. The server prices
    the booking; the price is fixed from this moment."""
    enforce(HOLD_LIMIT, str(principal.id))
    booking = await service.hold(
        session,
        settings,
        principal.user,
        court_id=data.court_id,
        start=data.start,
        slot_count=data.slot_count,
    )
    await session.commit()
    return await service.booking_out(session, booking, principal.user)


@router.get("", response_model=BookingPage)
async def my_bookings(
    scope: Scope = "upcoming",
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    principal: Principal = Depends(require_user),
    session: AsyncSession = Depends(get_session),
) -> BookingPage:
    """Your bookings. `upcoming`: confirmed and in progress; `history`: past and cancelled."""
    items, total = await service.list_mine(
        session, principal.user, scope, limit=limit, offset=offset
    )
    return BookingPage(items=items, total=total)


@router.get("/{booking_id}", response_model=BookingOut)
async def get_booking(
    booking_id: uuid.UUID,
    principal: Principal = Depends(require_user),
    session: AsyncSession = Depends(get_session),
) -> BookingOut:
    booking = await service.get_own(session, principal.user, booking_id)
    return await service.booking_out(session, booking, principal.user)


@router.post("/{booking_id}/confirm", response_model=BookingOut)
async def confirm_booking(
    booking_id: uuid.UUID,
    data: ConfirmIn,
    principal: Principal = Depends(require_user),
    session: AsyncSession = Depends(get_session),
    settings: Settings = Depends(get_settings),
) -> BookingOut:
    """Confirm a held booking. Payments are simulated until Phase 4: this stands in for a
    successful payment."""
    booking = await service.confirm(session, settings, principal.user, booking_id)
    await session.commit()
    return await service.booking_out(session, booking, principal.user)


@router.post("/{booking_id}/release", status_code=status.HTTP_204_NO_CONTENT)
async def release_hold(
    booking_id: uuid.UUID,
    principal: Principal = Depends(require_user),
    session: AsyncSession = Depends(get_session),
) -> Response:
    """Let go of a held slot so others can book it."""
    await service.release(session, principal.user, booking_id)
    await session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/{booking_id}/cancel", response_model=BookingOut)
async def cancel_booking(
    booking_id: uuid.UUID,
    principal: Principal = Depends(require_user),
    session: AsyncSession = Depends(get_session),
    settings: Settings = Depends(get_settings),
) -> BookingOut:
    """Cancel an upcoming booking. The refund follows the policy you accepted when booking."""
    booking = await service.cancel_by_player(session, settings, principal.user, booking_id)
    await session.commit()
    return await service.booking_out(session, booking, principal.user)


@router.get("/{booking_id}/calendar.ics", response_class=Response)
async def booking_calendar(
    booking_id: uuid.UUID,
    principal: Principal = Depends(require_user),
    session: AsyncSession = Depends(get_session),
    settings: Settings = Depends(get_settings),
) -> Response:
    """Download a calendar invite (.ics) for a confirmed booking."""
    booking = await service.get_own(session, principal.user, booking_id)
    body = await service.calendar_ics(session, settings, booking)
    return Response(
        body,
        media_type="text/calendar; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{booking.reference}.ics"'},
    )


# ------------------------------------------------------------------ facility side


@facility_router.get("/bookings", response_model=FacilityScheduleOut)
async def facility_bookings(
    date: date | None = None,
    access: FacilityAccess = Depends(member),
    session: AsyncSession = Depends(get_session),
) -> FacilityScheduleOut:
    """One facility-local day: every court's slots and the bookings on them (default today).
    Staff see players' names but not prices."""
    facility = await facilities.get_facility(session, access.facility_id)
    day = date or service.local_today(facility)
    return await service.facility_schedule(
        session, facility, day, show_prices=access.role == FacilityRole.MANAGER
    )


@facility_router.post("/bookings/{booking_id}/cancel", response_model=FacilityScheduleOut)
async def facility_cancel_booking(
    booking_id: uuid.UUID,
    data: FacilityCancelIn,
    access: FacilityAccess = Depends(manager_write),
    session: AsyncSession = Depends(get_session),
    settings: Settings = Depends(get_settings),
) -> FacilityScheduleOut:
    """Cancel a player's booking (refunded in full; the player is emailed the reason).
    Returns the refreshed schedule for the booking's day."""
    facility = await facilities.get_facility(session, access.facility_id)
    booking = await service.cancel_by_facility(
        session, settings, facility, booking_id, reason=data.reason, actor_id=access.principal.id
    )
    await session.commit()
    day = to_local(booking.starts_at, facility.timezone).date()
    return await service.facility_schedule(session, facility, day, show_prices=True)


@facility_router.get("/cancellation-policy", response_model=CancellationPolicy)
async def get_policy(
    access: FacilityAccess = Depends(member), session: AsyncSession = Depends(get_session)
) -> CancellationPolicy:
    facility = await facilities.get_facility(session, access.facility_id)
    return CancellationPolicy(tiers=[PolicyTier(**t) for t in facility.cancellation_policy])


@facility_router.put("/cancellation-policy", response_model=CancellationPolicy)
async def put_policy(
    data: CancellationPolicy,
    access: FacilityAccess = Depends(manager_write),
    session: AsyncSession = Depends(get_session),
) -> CancellationPolicy:
    """Set refund tiers for player cancellations. Existing bookings keep their old terms."""
    facility = await facilities.get_facility(session, access.facility_id, lock=True)
    tiers = [t.model_dump() for t in data.tiers]
    await facilities.set_cancellation_policy(session, facility, tiers, access.principal.id)
    await session.commit()
    return CancellationPolicy(tiers=[PolicyTier(**t) for t in facility.cancellation_policy])
