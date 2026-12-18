from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from app.core.validators import HourlyRate, WallTime, parse_hhmm
from app.modules.pricing.engine import TierName
from app.modules.pricing.models import DayType, PriceRuleKind

Label = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=60)]
Weekday = Annotated[int, Field(ge=0, le=6)]


class PriceRuleIn(BaseModel):
    """One pricing rule. Which fields apply depends on `kind`:

    - `date`: `on_date` required; optional `start_time`/`end_time` limit it to part of the day.
    - `time_window`: `start_time`/`end_time` required; optional `days_of_week` (0 = Monday).
    - `day_type`: `day_type` required (`weekday` = Mon-Fri, `weekend` = Sat-Sun).
    """

    model_config = ConfigDict(extra="forbid")

    # null = every court of the facility
    court_id: uuid.UUID | None = None
    kind: PriceRuleKind
    label: Label
    rate_minor: HourlyRate
    priority: int = Field(default=0, ge=0, le=100)
    on_date: date | None = None
    days_of_week: list[Weekday] | None = Field(default=None, min_length=1, max_length=7)
    day_type: DayType | None = None
    start_time: WallTime | None = None
    end_time: WallTime | None = None

    @model_validator(mode="after")
    def _window(self) -> PriceRuleIn:
        if (self.start_time is None) != (self.end_time is None):
            raise ValueError("Give both a start and an end time, or neither.")
        if (
            self.start_time is not None
            and self.end_time is not None
            and parse_hhmm(self.start_time) >= parse_hhmm(self.end_time)
        ):
            raise ValueError("Start time must be before end time.")
        if self.days_of_week is not None:
            self.days_of_week = sorted(set(self.days_of_week))
        return self

    @model_validator(mode="after")
    def _fields_for_kind(self) -> PriceRuleIn:
        match self.kind:
            case PriceRuleKind.DATE:
                if self.on_date is None:
                    raise ValueError("A date rule needs a date.")
                if self.day_type is not None or self.days_of_week is not None:
                    raise ValueError("A date rule can't have weekdays or a day type.")
            case PriceRuleKind.TIME_WINDOW:
                if self.start_time is None:
                    raise ValueError("A time-window rule needs a start and end time.")
                if self.on_date is not None or self.day_type is not None:
                    raise ValueError("A time-window rule can't have a date or day type.")
            case PriceRuleKind.DAY_TYPE:
                if self.day_type is None:
                    raise ValueError("Choose weekdays or weekends.")
                if (
                    self.on_date is not None
                    or self.start_time is not None
                    or self.days_of_week is not None
                ):
                    raise ValueError(
                        "A weekday/weekend rule applies all day; use a time window for hours."
                    )
        return self


class PriceRuleOut(BaseModel):
    id: uuid.UUID
    court_id: uuid.UUID | None
    kind: PriceRuleKind
    label: str
    rate_minor: int
    priority: int
    on_date: date | None
    days_of_week: list[int] | None
    day_type: DayType | None
    start_time: str | None
    end_time: str | None
    created_at: datetime


class PriceSlotOut(BaseModel):
    start: datetime
    end: datetime
    # Facility-local wall-clock times, "HH:MM".
    start_local: str
    end_local: str
    # null when no rule, court rate or facility default prices this slot.
    price_minor: int | None
    rate_minor: int | None
    tier: TierName | None
    label: str | None
    rule_id: uuid.UUID | None
    blocked: bool


class PriceDayOut(BaseModel):
    date: date
    weekday: int
    closed_reason: str | None
    slots: list[PriceSlotOut]


class PriceCalendarOut(BaseModel):
    court_id: uuid.UUID
    court_name: str
    currency: str
    timezone: str
    slot_minutes: int
    days: list[PriceDayOut]
