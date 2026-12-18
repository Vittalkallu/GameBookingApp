"""Courts and schedule. Any team member can read; only managers can change."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import get_session
from app.core.deps import FacilityAccess, require_facility_role
from app.modules.courts import service
from app.modules.courts.schemas import (
    BlockIn,
    BlockOut,
    ClosureIn,
    ClosureOut,
    CourtIn,
    CourtOut,
    CourtUpdateIn,
    WeeklyHoursIn,
    WeeklyHoursOut,
)
from app.modules.facilities.models import FacilityRole
from app.modules.facilities.service import get_facility

router = APIRouter(prefix="/facilities/{facility_id}", tags=["courts & schedule"])

member = require_facility_role()
manager_write = require_facility_role(FacilityRole.MANAGER, writable=True)


# ------------------------------------------------------------------ courts


@router.get("/courts", response_model=list[CourtOut])
async def list_courts(
    include_archived: bool = False,
    access: FacilityAccess = Depends(member),
    session: AsyncSession = Depends(get_session),
) -> list[CourtOut]:
    facility = await get_facility(session, access.facility_id)
    courts = await service.list_courts(session, facility.id, include_archived=include_archived)
    return [service.court_out(c, facility) for c in courts]


@router.post("/courts", response_model=CourtOut, status_code=status.HTTP_201_CREATED)
async def create_court(
    data: CourtIn,
    access: FacilityAccess = Depends(manager_write),
    session: AsyncSession = Depends(get_session),
) -> CourtOut:
    facility = await get_facility(session, access.facility_id)
    court = await service.create_court(session, facility, data, access.principal.id)
    await session.commit()
    return service.court_out(court, facility)


@router.patch("/courts/{court_id}", response_model=CourtOut)
async def update_court(
    court_id: uuid.UUID,
    data: CourtUpdateIn,
    access: FacilityAccess = Depends(manager_write),
    session: AsyncSession = Depends(get_session),
) -> CourtOut:
    facility = await get_facility(session, access.facility_id)
    court = await service.get_court(session, facility.id, court_id)
    await service.update_court(session, court, data, access.principal.id)
    await session.commit()
    return service.court_out(court, facility)


@router.delete("/courts/{court_id}", status_code=status.HTTP_204_NO_CONTENT)
async def archive_court(
    court_id: uuid.UUID,
    access: FacilityAccess = Depends(manager_write),
    session: AsyncSession = Depends(get_session),
) -> Response:
    """Archive the court: it disappears from schedules but past records keep it."""
    court = await service.get_court(session, access.facility_id, court_id)
    await service.archive_court(session, court, access.principal.id)
    await session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# ------------------------------------------------------------------ opening hours


@router.get("/hours", response_model=WeeklyHoursOut)
async def get_hours(
    access: FacilityAccess = Depends(member), session: AsyncSession = Depends(get_session)
) -> WeeklyHoursOut:
    return service.hours_out(await service.hours_by_weekday(session, access.facility_id))


@router.put("/hours", response_model=WeeklyHoursOut)
async def put_hours(
    data: WeeklyHoursIn,
    access: FacilityAccess = Depends(manager_write),
    session: AsyncSession = Depends(get_session),
) -> WeeklyHoursOut:
    """Set opening hours (facility-local). Days not included keep their current hours."""
    hours = await service.set_hours(session, access.facility_id, data, access.principal.id)
    await session.commit()
    return service.hours_out(hours)


# ------------------------------------------------------------------ closures


@router.get("/closures", response_model=list[ClosureOut])
async def list_closures(
    include_past: bool = False,
    access: FacilityAccess = Depends(member),
    session: AsyncSession = Depends(get_session),
) -> list[ClosureOut]:
    facility = await get_facility(session, access.facility_id)
    rows = await service.list_closures(session, facility, include_past=include_past)
    return [ClosureOut.model_validate(c) for c in rows]


@router.post("/closures", response_model=ClosureOut, status_code=status.HTTP_201_CREATED)
async def add_closure(
    data: ClosureIn,
    access: FacilityAccess = Depends(manager_write),
    session: AsyncSession = Depends(get_session),
) -> ClosureOut:
    facility = await get_facility(session, access.facility_id)
    closure = await service.add_closure(session, facility, data, access.principal.id)
    await session.commit()
    return ClosureOut.model_validate(closure)


@router.delete("/closures/{closure_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_closure(
    closure_id: uuid.UUID,
    access: FacilityAccess = Depends(manager_write),
    session: AsyncSession = Depends(get_session),
) -> Response:
    await service.delete_closure(session, access.facility_id, closure_id, access.principal.id)
    await session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# ------------------------------------------------------------------ maintenance blocks


@router.get("/blocks", response_model=list[BlockOut])
async def list_blocks(
    include_past: bool = False,
    access: FacilityAccess = Depends(member),
    session: AsyncSession = Depends(get_session),
) -> list[BlockOut]:
    facility = await get_facility(session, access.facility_id)
    rows = await service.list_blocks(session, facility.id, include_past=include_past)
    return [service.block_out(b, facility.timezone) for b in rows]


@router.post("/blocks", response_model=BlockOut, status_code=status.HTTP_201_CREATED)
async def add_block(
    data: BlockIn,
    access: FacilityAccess = Depends(manager_write),
    session: AsyncSession = Depends(get_session),
) -> BlockOut:
    facility = await get_facility(session, access.facility_id)
    block = await service.add_block(session, facility, data, access.principal.id)
    await session.commit()
    return service.block_out(block, facility.timezone)


@router.delete("/blocks/{block_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_block(
    block_id: uuid.UUID,
    access: FacilityAccess = Depends(manager_write),
    session: AsyncSession = Depends(get_session),
) -> Response:
    await service.delete_block(session, access.facility_id, block_id, access.principal.id)
    await session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
