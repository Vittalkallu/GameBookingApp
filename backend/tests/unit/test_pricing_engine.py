"""Pricing precedence and arithmetic."""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from hypothesis import given
from hypothesis import strategies as st

from app.modules.pricing.engine import Rate, RuleSpec, Tier, resolve_rate, slot_price
from app.modules.pricing.models import DayType, PriceRuleKind

NY = ZoneInfo("America/New_York")
COURT = uuid.uuid4()
OTHER_COURT = uuid.uuid4()
T0 = datetime(2027, 1, 1, tzinfo=UTC)
# Wednesday 2027-06-02 18:00 local; Saturday 2027-06-05.
WED_6PM = datetime(2027, 6, 2, 18, 0, tzinfo=NY)
SAT_10AM = datetime(2027, 6, 5, 10, 0, tzinfo=NY)


def rule(kind: PriceRuleKind, rate: int, *, age: int = 0, **kw: object) -> RuleSpec:
    return RuleSpec(
        id=uuid.uuid4(),
        kind=kind,
        court_id=kw.pop("court_id", None),  # type: ignore[arg-type]
        rate_minor=rate,
        priority=kw.pop("priority", 0),  # type: ignore[arg-type]
        created_at=T0 + timedelta(seconds=age),
        label=f"{kind}-{rate}",
        **kw,  # type: ignore[arg-type]
    )


def resolve(rules: list[RuleSpec], at: datetime, court_rate: int | None = 1500) -> Rate | None:
    return resolve_rate(
        rules=rules,
        court_id=COURT,
        court_rate_minor=court_rate,
        facility_rate_minor=1000,
        local_start=at,
    )


PEAK = rule(PriceRuleKind.TIME_WINDOW, 3000, start_minute=17 * 60, end_minute=21 * 60)
WEEKDAY = rule(PriceRuleKind.DAY_TYPE, 2000, day_type=DayType.WEEKDAY)
WEEKEND = rule(PriceRuleKind.DAY_TYPE, 2500, day_type=DayType.WEEKEND)
HOLIDAY = rule(PriceRuleKind.DATE, 4000, on_date=date(2027, 6, 2))


def test_full_precedence_ladder() -> None:
    all_rules = [PEAK, WEEKDAY, WEEKEND, HOLIDAY]
    assert resolve(all_rules, WED_6PM) == Rate(4000, Tier.DATE, HOLIDAY.label, HOLIDAY.id)
    assert resolve([PEAK, WEEKDAY], WED_6PM).tier == Tier.TIME_WINDOW  # type: ignore[union-attr]
    assert resolve([WEEKDAY, WEEKEND], WED_6PM).rate_minor == 2000  # type: ignore[union-attr]
    assert resolve([WEEKDAY, WEEKEND], SAT_10AM).rate_minor == 2500  # type: ignore[union-attr]
    assert resolve([], WED_6PM) == Rate(1500, Tier.COURT_BASE, "Court rate")
    assert resolve([], WED_6PM, court_rate=None) == Rate(
        1000, Tier.FACILITY_DEFAULT, "Standard rate"
    )


def test_nothing_prices_the_slot() -> None:
    assert (
        resolve_rate(
            rules=[], court_id=COURT, court_rate_minor=None, facility_rate_minor=None,
            local_start=WED_6PM,
        )
        is None
    )  # fmt: skip


def test_window_is_start_inclusive_end_exclusive() -> None:
    assert resolve([PEAK], WED_6PM.replace(hour=17)).rate_minor == 3000  # type: ignore[union-attr]
    assert resolve([PEAK], WED_6PM.replace(hour=21)).tier == Tier.COURT_BASE  # type: ignore[union-attr]


def test_time_window_limited_to_weekdays_listed() -> None:
    sat_only = rule(
        PriceRuleKind.TIME_WINDOW, 3500, start_minute=0, end_minute=1440, days_of_week=(5,)
    )
    assert resolve([sat_only], SAT_10AM).rate_minor == 3500  # type: ignore[union-attr]
    assert resolve([sat_only], WED_6PM).tier == Tier.COURT_BASE  # type: ignore[union-attr]


def test_date_rule_with_window_only_applies_inside_it() -> None:
    evening = rule(
        PriceRuleKind.DATE, 5000, on_date=date(2027, 6, 2), start_minute=19 * 60, end_minute=1440
    )
    assert resolve([evening, PEAK], WED_6PM).rate_minor == 3000  # type: ignore[union-attr]
    assert resolve([evening, PEAK], WED_6PM.replace(hour=19)).rate_minor == 5000  # type: ignore[union-attr]


def test_ties_court_specific_then_priority_then_newest() -> None:
    wide = rule(PriceRuleKind.DAY_TYPE, 2000, day_type=DayType.WEEKDAY, priority=50)
    court = rule(PriceRuleKind.DAY_TYPE, 2200, day_type=DayType.WEEKDAY, court_id=COURT)
    other = rule(PriceRuleKind.DAY_TYPE, 9900, day_type=DayType.WEEKDAY, court_id=OTHER_COURT)
    # Court-specific wins over a facility-wide rule even with lower priority; other courts'
    # rules never apply.
    assert resolve([wide, court, other], WED_6PM).rate_minor == 2200  # type: ignore[union-attr]

    low = rule(PriceRuleKind.DAY_TYPE, 2000, day_type=DayType.WEEKDAY, priority=1, age=10)
    high = rule(PriceRuleKind.DAY_TYPE, 2100, day_type=DayType.WEEKDAY, priority=2, age=0)
    assert resolve([low, high], WED_6PM).rate_minor == 2100  # type: ignore[union-attr]

    old = rule(PriceRuleKind.DAY_TYPE, 2000, day_type=DayType.WEEKDAY, age=0)
    new = rule(PriceRuleKind.DAY_TYPE, 2300, day_type=DayType.WEEKDAY, age=5)
    assert resolve([new, old], WED_6PM).rate_minor == 2300  # type: ignore[union-attr]


def test_higher_tier_beats_court_specific_lower_tier() -> None:
    court_weekday = rule(
        PriceRuleKind.DAY_TYPE, 2200, day_type=DayType.WEEKDAY, court_id=COURT, priority=100
    )
    assert resolve([court_weekday, PEAK], WED_6PM).rate_minor == 3000  # type: ignore[union-attr]


@pytest.mark.parametrize(
    ("rate", "minutes", "expected"),
    [(2000, 60, 2000), (2000, 30, 1000), (2000, 90, 3000), (1999, 30, 1000), (1001, 30, 501),
     (1, 30, 1), (1, 29, 0), (0, 60, 0)],
)  # fmt: skip
def test_slot_price_rounds_half_up(rate: int, minutes: int, expected: int) -> None:
    assert slot_price(rate, minutes) == expected


def test_slot_price_rejects_nonsense() -> None:
    with pytest.raises(ValueError):
        slot_price(-1, 60)
    with pytest.raises(ValueError):
        slot_price(100, 0)


@given(rate=st.integers(0, 1_000_000), minutes=st.sampled_from([30, 60, 90]))
def test_slot_price_is_within_half_a_cent_of_exact(rate: int, minutes: int) -> None:
    price = slot_price(rate, minutes)
    assert abs(price - rate * minutes / 60) <= 0.5


@given(
    rates=st.lists(st.integers(0, 100_000), min_size=1, max_size=6),
    hour=st.integers(0, 23),
    day=st.integers(1, 28),
)
def test_a_matching_date_rule_always_wins(rates: list[int], hour: int, day: int) -> None:
    at = datetime(2027, 2, day, hour, tzinfo=NY)
    others = [
        rule(PriceRuleKind.TIME_WINDOW, r, start_minute=0, end_minute=1440, priority=100,
             court_id=COURT, age=i)
        for i, r in enumerate(rates)
    ]  # fmt: skip
    date_rule = rule(PriceRuleKind.DATE, 7777, on_date=at.date())
    assert resolve([*others, date_rule], at).rule_id == date_rule.id  # type: ignore[union-attr]
