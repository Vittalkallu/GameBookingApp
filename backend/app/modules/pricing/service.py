"""Price rules CRUD, the price calendar preview, and quotes (used by booking in Phase 3).

Bookings will store the price they were quoted, so changing rules never alters an existing
booking.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import Conflict, NotFound
from app.core.tz import format_minute, local_to_utc, minute_of_day, to_local
from app.core.validators import parse_hhmm
from app.modules.audit.service import record as audit
from app.modules.courts import service as courts
from app.modules.courts.models import Court
from app.modules.courts.schedule import blocking, closure_for, day_slots
from app.modules.facilities.models import Facility
from app.modules.pricing.engine import Rate, RuleSpec, resolve_rate, slot_price
from app.modules.pricing.models import PriceRule
from app.modules.pricing.schemas import (
    PriceCalendarOut,
    PriceDayOut,
    PriceRuleIn,
    PriceRuleOut,
    PriceSlotOut,
)

MAX_RULES_PER_FACILITY = 200
MAX_CALENDAR_DAYS = 14


def rule_out(rule: PriceRule) -> PriceRuleOut:
    return PriceRuleOut(
        id=rule.id,
        court_id=rule.court_id,
        kind=rule.kind,
        label=rule.label,
        rate_minor=rule.rate_minor,
        priority=rule.priority,
        on_date=rule.on_date,
        days_of_week=list(rule.days_of_week) if rule.days_of_week else None,
        day_type=rule.day_type,
        start_time=format_minute(rule.start_minute) if rule.start_minute is not None else None,
        end_time=format_minute(rule.end_minute) if rule.end_minute is not None else None,
        created_at=rule.created_at,
    )


def _snapshot(rule: PriceRule) -> dict[str, Any]:
    return rule_out(rule).model_dump(mode="json", exclude={"id", "created_at"})


def _spec(rule: PriceRule) -> RuleSpec:
    return RuleSpec(
        id=rule.id,
        kind=rule.kind,
        court_id=rule.court_id,
        rate_minor=rule.rate_minor,
        priority=rule.priority,
        created_at=rule.created_at,
        label=rule.label,
        on_date=rule.on_date,
        days_of_week=tuple(rule.days_of_week) if rule.days_of_week else None,
        day_type=rule.day_type,
        start_minute=rule.start_minute,
        end_minute=rule.end_minute,
    )


async def list_rules(session: AsyncSession, facility_id: uuid.UUID) -> list[PriceRule]:
    return list(
        (
            await session.scalars(
                select(PriceRule)
                .where(PriceRule.facility_id == facility_id)
                .order_by(
                    PriceRule.kind, PriceRule.on_date, PriceRule.start_minute, PriceRule.created_at
                )
            )
        ).all()
    )


async def get_rule(session: AsyncSession, facility_id: uuid.UUID, rule_id: uuid.UUID) -> PriceRule:
    rule = await session.get(PriceRule, rule_id)
    if rule is None or rule.facility_id != facility_id:
        raise NotFound("Price rule not found.")
    return rule


def _apply(rule: PriceRule, data: PriceRuleIn) -> None:
    rule.court_id = data.court_id
    rule.kind = data.kind
    rule.label = data.label
    rule.rate_minor = data.rate_minor
    rule.priority = data.priority
    rule.on_date = data.on_date
    rule.days_of_week = data.days_of_week
    rule.day_type = data.day_type
    rule.start_minute = parse_hhmm(data.start_time) if data.start_time else None
    rule.end_minute = parse_hhmm(data.end_time) if data.end_time else None


async def create_rule(
    session: AsyncSession, facility_id: uuid.UUID, data: PriceRuleIn, actor_id: uuid.UUID
) -> PriceRule:
    count = await session.scalar(select(func.count()).where(PriceRule.facility_id == facility_id))
    if (count or 0) >= MAX_RULES_PER_FACILITY:
        raise Conflict(
            f"A facility can have up to {MAX_RULES_PER_FACILITY} price rules.", code="rule_limit"
        )
    if data.court_id is not None:
        await courts.get_court(session, facility_id, data.court_id)
    rule = PriceRule(facility_id=facility_id)
    _apply(rule, data)
    session.add(rule)
    await session.flush()
    await session.refresh(rule)
    await audit(
        session,
        actor_id=actor_id,
        action="pricing.rule_created",
        entity_type="price_rule",
        entity_id=rule.id,
        facility_id=facility_id,
        after=_snapshot(rule),
    )
    return rule


async def update_rule(
    session: AsyncSession, rule: PriceRule, data: PriceRuleIn, actor_id: uuid.UUID
) -> None:
    if data.court_id is not None:
        await courts.get_court(session, rule.facility_id, data.court_id)
    before = _snapshot(rule)
    _apply(rule, data)
    await session.flush()
    await session.refresh(rule)
    await audit(
        session,
        actor_id=actor_id,
        action="pricing.rule_updated",
        entity_type="price_rule",
        entity_id=rule.id,
        facility_id=rule.facility_id,
        before=before,
        after=_snapshot(rule),
    )


async def delete_rule(session: AsyncSession, rule: PriceRule, actor_id: uuid.UUID) -> None:
    before = _snapshot(rule)
    await session.delete(rule)
    await audit(
        session,
        actor_id=actor_id,
        action="pricing.rule_deleted",
        entity_type="price_rule",
        entity_id=rule.id,
        facility_id=rule.facility_id,
        before=before,
    )


# ------------------------------------------------------------------ quotes and calendar


@dataclass(frozen=True)
class Quote:
    rate: Rate
    minutes: int
    price_minor: int
    currency: str


async def rule_specs(session: AsyncSession, facility_id: uuid.UUID) -> list[RuleSpec]:
    return [_spec(r) for r in await list_rules(session, facility_id)]


def quote_with(
    *,
    facility: Facility,
    court: Court,
    specs: list[RuleSpec],
    start: datetime,
    minutes: int,
) -> Quote | None:
    rate = resolve_rate(
        rules=specs,
        court_id=court.id,
        court_rate_minor=court.hourly_rate_minor,
        facility_rate_minor=facility.default_hourly_rate_minor,
        local_start=to_local(start, facility.timezone),
    )
    if rate is None:
        return None
    return Quote(rate, minutes, slot_price(rate.rate_minor, minutes), facility.currency)


async def unpriced_court_names(session: AsyncSession, facility: Facility) -> list[str]:
    """Active courts with neither a court rate nor a facility default rate to fall back on."""
    if facility.default_hourly_rate_minor is not None:
        return []
    return [
        c.name
        for c in await courts.list_courts(session, facility.id)
        if c.is_active and c.hourly_rate_minor is None
    ]


def _end_label(local_start: datetime, local_end: datetime) -> str:
    """A slot ending at the next local midnight reads "24:00", not "00:00"."""
    if local_end.date() != local_start.date() and minute_of_day(local_end) == 0:
        return "24:00"
    return format_minute(minute_of_day(local_end))


async def price_calendar(
    session: AsyncSession, facility: Facility, court: Court, start: date, days: int
) -> PriceCalendarOut:
    days = max(1, min(days, MAX_CALENDAR_DAYS))
    end = start + timedelta(days=days - 1)
    tz = facility.timezone
    slot_minutes = court.slot_minutes or facility.default_slot_minutes
    hours = await courts.hours_by_weekday(session, facility.id)
    closures = await courts.closures_between(session, facility.id, start, end)
    blocks = await courts.blocks_between(
        session, facility.id, local_to_utc(start, 0, tz), local_to_utc(end, 1440, tz)
    )
    specs = await rule_specs(session, facility.id)

    out_days: list[PriceDayOut] = []
    for offset in range(days):
        day = start + timedelta(days=offset)
        closure = closure_for(day, closures)
        slots: list[PriceSlotOut] = []
        if closure is None:
            for slot in day_slots(day, tz, hours.get(day.weekday(), []), slot_minutes):
                q = quote_with(
                    facility=facility,
                    court=court,
                    specs=specs,
                    start=slot.start,
                    minutes=slot_minutes,
                )
                local_start, local_end = to_local(slot.start, tz), to_local(slot.end, tz)
                slots.append(
                    PriceSlotOut(
                        start=slot.start,
                        end=slot.end,
                        start_local=format_minute(minute_of_day(local_start)),
                        end_local=_end_label(local_start, local_end),
                        price_minor=q.price_minor if q else None,
                        rate_minor=q.rate.rate_minor if q else None,
                        tier=q.rate.tier_name if q else None,
                        label=q.rate.label if q else None,
                        rule_id=q.rate.rule_id if q else None,
                        blocked=blocking(slot, court.id, blocks) is not None,
                    )
                )
        out_days.append(
            PriceDayOut(
                date=day,
                weekday=day.weekday(),
                closed_reason=closure.reason if closure else None,
                slots=slots,
            )
        )
    return PriceCalendarOut(
        court_id=court.id,
        court_name=court.name,
        currency=facility.currency,
        timezone=tz,
        slot_minutes=slot_minutes,
        days=out_days,
    )
