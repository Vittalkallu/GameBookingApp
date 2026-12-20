"""Reusable Pydantic field types."""

from __future__ import annotations

import re
from datetime import date
from typing import Annotated

from pydantic import AfterValidator, Field

from app.core.clock import utcnow

MIN_AGE_YEARS = 18


def age_on(dob: date, today: date) -> int:
    return today.year - dob.year - ((today.month, today.day) < (dob.month, dob.day))


def _check_dob(v: date) -> date:
    today = utcnow().date()
    if v.year < 1900 or v > today:
        raise ValueError("Enter a valid date of birth.")
    if age_on(v, today) < MIN_AGE_YEARS:
        raise ValueError(f"You must be at least {MIN_AGE_YEARS} years old to use CourtBook.")
    return v


DateOfBirth = Annotated[date, AfterValidator(_check_dob)]


# ------------------------------------------------------------------ wall-clock times and money

_HHMM = re.compile(r"^(?:(?:[01]\d|2[0-3]):[0-5]\d|24:00)$")


def parse_hhmm(value: str) -> int:
    """'06:30' -> 390. '24:00' (end of day) -> 1440."""
    if not _HHMM.fullmatch(value):
        raise ValueError("Use 24-hour HH:MM, e.g. 06:00 or 21:30.")
    hours, minutes = value.split(":")
    return int(hours) * 60 + int(minutes)


def _check_wall_time(v: str) -> str:
    minute = parse_hhmm(v)
    if minute % 15:
        raise ValueError("Times must be on a quarter hour (:00, :15, :30 or :45).")
    return v


# A facility-local time of day on a quarter hour, "HH:MM" (24:00 allowed as an end time).
WallTime = Annotated[str, AfterValidator(_check_wall_time)]

MAX_HOURLY_RATE_MINOR = 1_000_000  # $10,000.00 per hour: a typo guard, not a business rule
# An hourly rate in minor units (cents for USD).
HourlyRate = Annotated[int, Field(ge=0, le=MAX_HOURLY_RATE_MINOR)]
