"""Pure pricing engine. No database access; the server is the only place prices are computed.

Rule: every rule is an hourly rate. The rate for a slot is the one in force at the slot's local
start time; slot price = rate x minutes / 60, rounded half-up to the minor unit.

Precedence (highest first):
    1. specific date   (optionally limited to a time window of that date)
    2. time window     (e.g. peak 17:00-21:00, optionally only on some weekdays)
    3. weekday/weekend
    4. court base rate
    5. facility default rate
At equal tier: court-specific beats facility-wide, then higher priority, then newest.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, datetime
from enum import IntEnum, StrEnum

from app.modules.pricing.models import DayType, PriceRuleKind


class Tier(IntEnum):
    FACILITY_DEFAULT = 0
    COURT_BASE = 1
    DAY_TYPE = 2
    TIME_WINDOW = 3
    DATE = 4


class TierName(StrEnum):
    FACILITY_DEFAULT = "facility_default"
    COURT_BASE = "court_base"
    DAY_TYPE = "day_type"
    TIME_WINDOW = "time_window"
    DATE = "date"


TIER_NAMES = {
    Tier.FACILITY_DEFAULT: TierName.FACILITY_DEFAULT,
    Tier.COURT_BASE: TierName.COURT_BASE,
    Tier.DAY_TYPE: TierName.DAY_TYPE,
    Tier.TIME_WINDOW: TierName.TIME_WINDOW,
    Tier.DATE: TierName.DATE,
}

KIND_TIER = {
    PriceRuleKind.DATE: Tier.DATE,
    PriceRuleKind.TIME_WINDOW: Tier.TIME_WINDOW,
    PriceRuleKind.DAY_TYPE: Tier.DAY_TYPE,
}

WEEKEND = frozenset({5, 6})


@dataclass(frozen=True)
class RuleSpec:
    id: uuid.UUID
    kind: PriceRuleKind
    court_id: uuid.UUID | None
    rate_minor: int
    priority: int
    created_at: datetime
    label: str
    on_date: date | None = None
    days_of_week: tuple[int, ...] | None = None
    day_type: DayType | None = None
    start_minute: int | None = None
    end_minute: int | None = None


@dataclass(frozen=True)
class Rate:
    rate_minor: int
    tier: Tier
    label: str
    rule_id: uuid.UUID | None = None

    @property
    def tier_name(self) -> TierName:
        return TIER_NAMES[self.tier]


def _in_window(rule: RuleSpec, minute: int) -> bool:
    if rule.start_minute is None or rule.end_minute is None:
        return True
    return rule.start_minute <= minute < rule.end_minute


def matches(rule: RuleSpec, local_start: datetime) -> bool:
    """Does `rule` apply at this facility-local wall-clock time?"""
    day = local_start.date()
    weekday = local_start.weekday()
    minute = local_start.hour * 60 + local_start.minute
    match rule.kind:
        case PriceRuleKind.DATE:
            return rule.on_date == day and _in_window(rule, minute)
        case PriceRuleKind.TIME_WINDOW:
            days_ok = not rule.days_of_week or weekday in rule.days_of_week
            return days_ok and _in_window(rule, minute)
        case PriceRuleKind.DAY_TYPE:
            is_weekend = weekday in WEEKEND
            return (rule.day_type == DayType.WEEKEND) == is_weekend
    return False  # pragma: no cover


def _rank(rule: RuleSpec) -> tuple[int, int, int, datetime]:
    return (KIND_TIER[rule.kind], rule.court_id is not None, rule.priority, rule.created_at)


def resolve_rate(
    *,
    rules: Iterable[RuleSpec],
    court_id: uuid.UUID,
    court_rate_minor: int | None,
    facility_rate_minor: int | None,
    local_start: datetime,
) -> Rate | None:
    """The hourly rate in force for `court_id` at `local_start`, or None if nothing prices it."""
    candidates = [
        r
        for r in rules
        if (r.court_id is None or r.court_id == court_id) and matches(r, local_start)
    ]
    if candidates:
        best = max(candidates, key=_rank)
        return Rate(best.rate_minor, KIND_TIER[best.kind], best.label, best.id)
    if court_rate_minor is not None:
        return Rate(court_rate_minor, Tier.COURT_BASE, "Court rate")
    if facility_rate_minor is not None:
        return Rate(facility_rate_minor, Tier.FACILITY_DEFAULT, "Standard rate")
    return None


def slot_price(rate_minor: int, minutes: int) -> int:
    """rate x minutes / 60, rounded half-up to a whole minor unit (all integers)."""
    if rate_minor < 0 or minutes <= 0:
        raise ValueError("rate must be >= 0 and minutes > 0")
    return (rate_minor * minutes + 30) // 60
