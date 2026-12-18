"""Reusable Pydantic field types."""

from __future__ import annotations

from datetime import date
from typing import Annotated

from pydantic import AfterValidator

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
