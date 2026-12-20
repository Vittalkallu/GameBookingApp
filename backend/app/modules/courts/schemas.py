from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from app.core.catalog import SPORTS
from app.core.validators import HourlyRate, WallTime, parse_hhmm

Sport = Annotated[str, StringConstraints(pattern="^(" + "|".join(SPORTS) + ")$")]
CourtName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)]
Surface = Annotated[str, StringConstraints(strip_whitespace=True, max_length=60)]
ShortReason = Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=200)]


class CourtIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: CourtName
    sport: Sport
    indoor: bool = True
    surface: Surface | None = None
    # null = use the facility's default slot length
    slot_minutes: Literal[30, 60, 90] | None = None
    # null = no court base rate (falls back to the facility default rate)
    hourly_rate_minor: HourlyRate | None = None
    is_active: bool = True
    sort_order: int = Field(default=0, ge=0, le=1000)


class CourtUpdateIn(BaseModel):
    """Partial update; send null to clear an optional field."""

    model_config = ConfigDict(extra="forbid")

    name: CourtName | None = None
    sport: Sport | None = None
    indoor: bool | None = None
    surface: Surface | None = None
    slot_minutes: Literal[30, 60, 90] | None = None
    hourly_rate_minor: HourlyRate | None = None
    is_active: bool | None = None
    sort_order: int | None = Field(default=None, ge=0, le=1000)

    @model_validator(mode="after")
    def _no_null_required(self) -> CourtUpdateIn:
        for key in ("name", "sport", "indoor", "is_active", "sort_order"):
            if key in self.model_fields_set and getattr(self, key) is None:
                raise ValueError(f"{key} can't be empty.")
        return self


class CourtOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    sport: str
    indoor: bool
    surface: str | None
    slot_minutes: int | None
    # Slot length actually used (court override or facility default).
    effective_slot_minutes: int
    hourly_rate_minor: int | None
    is_active: bool
    sort_order: int
    archived: bool


# ------------------------------------------------------------------ opening hours


class HoursInterval(BaseModel):
    model_config = ConfigDict(extra="forbid")

    open: WallTime
    close: WallTime

    @model_validator(mode="after")
    def _ordered(self) -> HoursInterval:
        if parse_hhmm(self.open) >= parse_hhmm(self.close):
            raise ValueError("Opening time must be before closing time.")
        if self.open == "24:00":
            raise ValueError("Opening time can't be 24:00.")
        return self


class HoursDay(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # 0 = Monday … 6 = Sunday
    weekday: int = Field(ge=0, le=6)
    # Empty = closed all day.
    intervals: list[HoursInterval] = Field(default_factory=list, max_length=6)


class WeeklyHoursIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    days: list[HoursDay] = Field(max_length=7)

    @model_validator(mode="after")
    def _unique_days(self) -> WeeklyHoursIn:
        weekdays = [d.weekday for d in self.days]
        if len(weekdays) != len(set(weekdays)):
            raise ValueError("Each weekday can appear only once.")
        return self


class WeeklyHoursOut(BaseModel):
    # Always seven entries, Monday first.
    days: list[HoursDay]


# ------------------------------------------------------------------ closures and blocks


class ClosureIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    start_date: date
    end_date: date
    reason: ShortReason

    @model_validator(mode="after")
    def _range(self) -> ClosureIn:
        if self.end_date < self.start_date:
            raise ValueError("End date can't be before start date.")
        if (self.end_date - self.start_date).days > 365:
            raise ValueError("A closure can be at most a year long.")
        return self


class ClosureOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    start_date: date
    end_date: date
    reason: str


class BlockIn(BaseModel):
    """Times are facility-local wall-clock times without an offset, e.g. 2027-03-01T08:00."""

    model_config = ConfigDict(extra="forbid")

    # null = every court
    court_id: uuid.UUID | None = None
    starts_local: datetime
    ends_local: datetime
    reason: ShortReason

    @model_validator(mode="after")
    def _range(self) -> BlockIn:
        if self.starts_local.tzinfo is not None or self.ends_local.tzinfo is not None:
            raise ValueError("Give local times without a time-zone offset.")
        if self.ends_local <= self.starts_local:
            raise ValueError("End must be after start.")
        if (self.ends_local - self.starts_local).days > 31:
            raise ValueError("A maintenance block can be at most 31 days. Use a closure instead.")
        return self


class BlockOut(BaseModel):
    id: uuid.UUID
    court_id: uuid.UUID | None
    starts_at: datetime
    ends_at: datetime
    # Facility-local wall-clock times, "YYYY-MM-DDTHH:MM".
    starts_local: str
    ends_local: str
    reason: str
