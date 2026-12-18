"""Platform owner: review, approve, reject, suspend and reinstate facilities."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Query
from sqlalchemy import case, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.core.db import get_session
from app.core.deps import Principal, require_owner
from app.modules.courts import service as courts
from app.modules.courts.schemas import CourtOut, WeeklyHoursOut
from app.modules.facilities import lifecycle
from app.modules.facilities.models import Facility, FacilityStatus
from app.modules.facilities.schemas import (
    AdminFacilityOut,
    AdminFacilityPage,
    AdminFacilityRow,
    ReasonIn,
)
from app.modules.facilities.service import get_facility

router = APIRouter(
    prefix="/admin/facilities", tags=["admin"], dependencies=[Depends(require_owner)]
)


@router.get("", response_model=AdminFacilityPage)
async def list_facilities(
    status: FacilityStatus | None = None,
    q: str | None = Query(default=None, max_length=100),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=25, ge=1, le=100),
    session: AsyncSession = Depends(get_session),
) -> AdminFacilityPage:
    """Facilities, pending reviews first (oldest submission first), then newest."""
    stmt = select(Facility)
    if status:
        stmt = stmt.where(Facility.status == status)
    if q:
        like = f"%{q.replace('%', r'\%').replace('_', r'\_')}%"
        stmt = stmt.where(or_(Facility.name.ilike(like), Facility.city.ilike(like)))
    total = await session.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    pending_first = case((Facility.status == FacilityStatus.PENDING_REVIEW, 0), else_=1)
    rows = (
        await session.scalars(
            stmt.order_by(
                pending_first, Facility.submitted_at.asc().nulls_last(), Facility.created_at.desc()
            )
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
    ).all()
    counts = await courts.court_counts(session, [f.id for f in rows])
    return AdminFacilityPage(
        items=[
            AdminFacilityRow(
                id=f.id,
                name=f.name,
                status=f.status,
                city=f.city,
                state=f.state,
                court_count=counts.get(f.id, 0),
                submitted_at=f.submitted_at,
                created_at=f.created_at,
            )
            for f in rows
        ],
        total=total,
        page=page,
        page_size=page_size,
    )


@router.get("/{facility_id}", response_model=AdminFacilityOut)
async def get_admin_facility(
    facility_id: uuid.UUID,
    owner: Principal = Depends(require_owner),
    session: AsyncSession = Depends(get_session),
    settings: Settings = Depends(get_settings),
) -> AdminFacilityOut:
    facility = await get_facility(session, facility_id)
    return await lifecycle.admin_facility_out(session, settings, facility, owner.id)


@router.get("/{facility_id}/courts", response_model=list[CourtOut])
async def get_admin_facility_courts(
    facility_id: uuid.UUID, session: AsyncSession = Depends(get_session)
) -> list[CourtOut]:
    facility = await get_facility(session, facility_id)
    return [courts.court_out(c, facility) for c in await courts.list_courts(session, facility.id)]


@router.get("/{facility_id}/hours", response_model=WeeklyHoursOut)
async def get_admin_facility_hours(
    facility_id: uuid.UUID, session: AsyncSession = Depends(get_session)
) -> WeeklyHoursOut:
    facility = await get_facility(session, facility_id)
    return courts.hours_out(await courts.hours_by_weekday(session, facility.id))


async def _transition(
    session: AsyncSession, settings: Settings, facility_id: uuid.UUID, owner_id: uuid.UUID
) -> AdminFacilityOut:
    await session.commit()
    facility = await get_facility(session, facility_id)
    return await lifecycle.admin_facility_out(session, settings, facility, owner_id)


@router.post("/{facility_id}/approve", response_model=AdminFacilityOut)
async def approve(
    facility_id: uuid.UUID,
    owner: Principal = Depends(require_owner),
    session: AsyncSession = Depends(get_session),
    settings: Settings = Depends(get_settings),
) -> AdminFacilityOut:
    facility = await get_facility(session, facility_id, lock=True)
    await lifecycle.approve(session, settings, facility, owner.id)
    return await _transition(session, settings, facility_id, owner.id)


@router.post("/{facility_id}/reject", response_model=AdminFacilityOut)
async def reject(
    facility_id: uuid.UUID,
    data: ReasonIn,
    owner: Principal = Depends(require_owner),
    session: AsyncSession = Depends(get_session),
    settings: Settings = Depends(get_settings),
) -> AdminFacilityOut:
    """Send the facility back to its managers with a reason (emailed to them)."""
    facility = await get_facility(session, facility_id, lock=True)
    await lifecycle.reject(session, settings, facility, owner.id, data.reason)
    return await _transition(session, settings, facility_id, owner.id)


@router.post("/{facility_id}/suspend", response_model=AdminFacilityOut)
async def suspend(
    facility_id: uuid.UUID,
    data: ReasonIn,
    owner: Principal = Depends(require_owner),
    session: AsyncSession = Depends(get_session),
    settings: Settings = Depends(get_settings),
) -> AdminFacilityOut:
    """Hide an approved facility and freeze its settings."""
    facility = await get_facility(session, facility_id, lock=True)
    await lifecycle.suspend(session, settings, facility, owner.id, data.reason)
    return await _transition(session, settings, facility_id, owner.id)


@router.post("/{facility_id}/reinstate", response_model=AdminFacilityOut)
async def reinstate(
    facility_id: uuid.UUID,
    owner: Principal = Depends(require_owner),
    session: AsyncSession = Depends(get_session),
    settings: Settings = Depends(get_settings),
) -> AdminFacilityOut:
    facility = await get_facility(session, facility_id, lock=True)
    await lifecycle.reinstate(session, settings, facility, owner.id)
    return await _transition(session, settings, facility_id, owner.id)
