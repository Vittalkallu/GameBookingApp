"""Pricing: managers only (staff have no access to pricing)."""

from __future__ import annotations

import uuid
from datetime import date

from fastapi import APIRouter, Depends, Query, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import get_session
from app.core.deps import FacilityAccess, require_facility_role
from app.modules.courts import service as courts
from app.modules.facilities.models import FacilityRole
from app.modules.facilities.service import get_facility
from app.modules.pricing import service
from app.modules.pricing.schemas import PriceCalendarOut, PriceRuleIn, PriceRuleOut

router = APIRouter(prefix="/facilities/{facility_id}", tags=["pricing"])

manager = require_facility_role(FacilityRole.MANAGER)
manager_write = require_facility_role(FacilityRole.MANAGER, writable=True)


@router.get("/price-rules", response_model=list[PriceRuleOut])
async def list_rules(
    access: FacilityAccess = Depends(manager), session: AsyncSession = Depends(get_session)
) -> list[PriceRuleOut]:
    return [service.rule_out(r) for r in await service.list_rules(session, access.facility_id)]


@router.post("/price-rules", response_model=PriceRuleOut, status_code=status.HTTP_201_CREATED)
async def create_rule(
    data: PriceRuleIn,
    access: FacilityAccess = Depends(manager_write),
    session: AsyncSession = Depends(get_session),
) -> PriceRuleOut:
    rule = await service.create_rule(session, access.facility_id, data, access.principal.id)
    await session.commit()
    return service.rule_out(rule)


@router.put("/price-rules/{rule_id}", response_model=PriceRuleOut)
async def update_rule(
    rule_id: uuid.UUID,
    data: PriceRuleIn,
    access: FacilityAccess = Depends(manager_write),
    session: AsyncSession = Depends(get_session),
) -> PriceRuleOut:
    rule = await service.get_rule(session, access.facility_id, rule_id)
    await service.update_rule(session, rule, data, access.principal.id)
    await session.commit()
    return service.rule_out(rule)


@router.delete("/price-rules/{rule_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_rule(
    rule_id: uuid.UUID,
    access: FacilityAccess = Depends(manager_write),
    session: AsyncSession = Depends(get_session),
) -> Response:
    rule = await service.get_rule(session, access.facility_id, rule_id)
    await service.delete_rule(session, rule, access.principal.id)
    await session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/price-calendar", response_model=PriceCalendarOut)
async def price_calendar(
    court_id: uuid.UUID,
    start: date | None = None,
    days: int = Query(default=7, ge=1, le=service.MAX_CALENDAR_DAYS),
    access: FacilityAccess = Depends(manager),
    session: AsyncSession = Depends(get_session),
) -> PriceCalendarOut:
    """Preview the price of every slot for one court, `days` days from `start` (facility-local,
    default today), applying hours, closures, maintenance blocks and the pricing precedence."""
    facility = await get_facility(session, access.facility_id)
    court = await courts.get_court(session, facility.id, court_id)
    return await service.price_calendar(
        session, facility, court, start or courts.local_today(facility), days
    )
