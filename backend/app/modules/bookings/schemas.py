from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator

from app.modules.bookings.availability import SlotStatus
from app.modules.bookings.models import BookingStatus
from app.modules.bookings.policy import MAX_HOURS, MAX_TIERS, normalise

MAX_SLOTS_PER_BOOKING = 3

Reason = Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=500)]


# ------------------------------------------------------------------ cancellation policy


class PolicyTier(BaseModel):
    model_config = ConfigDict(extra="forbid")

    min_hours_before: int = Field(ge=0, le=MAX_HOURS)
    refund_percent: int = Field(ge=0, le=100)


class CancellationPolicy(BaseModel):
    """Refund tiers for player cancellations, longest notice first. Empty = no refunds.
    Cancellations by the facility are always refunded in full."""

    model_config = ConfigDict(extra="forbid")

    tiers: list[PolicyTier] = Field(max_length=MAX_TIERS)

    @field_validator("tiers")
    @classmethod
    def _sane(cls, v: list[PolicyTier]) -> list[PolicyTier]:
        ordered = normalise([{**t.model_dump()} for t in v])  # type: ignore[typeddict-item]
        return [PolicyTier(**t) for t in ordered]


# ------------------------------------------------------------------ availability


class SlotOut(BaseModel):
    start: datetime
    end: datetime
    # Facility-local wall-clock times, "HH:MM" ("24:00" = midnight at the end of the day).
    start_local: str
    end_local: str
    status: SlotStatus
    # null when the slot can't be priced (then it's also blocked).
    price_minor: int | None
    # True when the hold/booking on this slot is yours.
    mine: bool = False


class CourtAvailabilityOut(BaseModel):
    court_id: uuid.UUID
    name: str
    sport: str
    indoor: bool
    slot_minutes: int
    slots: list[SlotOut]


class AvailabilityOut(BaseModel):
    facility_id: uuid.UUID
    date: date
    timezone: str
    currency: str
    closed_reason: str | None
    hold_minutes: int
    max_slots_per_booking: int
    courts: list[CourtAvailabilityOut]


# ------------------------------------------------------------------ bookings


class HoldIn(BaseModel):
    """Hold 1-3 back-to-back slots on one court while you check out."""

    model_config = ConfigDict(extra="forbid")

    court_id: uuid.UUID
    # Start of the first slot, as returned by the availability endpoint (UTC).
    start: datetime
    slot_count: int = Field(default=1, ge=1, le=MAX_SLOTS_PER_BOOKING)

    @field_validator("start")
    @classmethod
    def _aware(cls, v: datetime) -> datetime:
        if v.tzinfo is None:
            raise ValueError("Send the slot start with its time zone (as given by availability).")
        return v


class ConfirmIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # The player has seen the cancellation policy and the price.
    accept_cancellation_policy: Literal[True]


class PriceLineOut(BaseModel):
    start_local: str
    end_local: str
    rate_minor: int
    label: str
    price_minor: int


class BookingFacilityOut(BaseModel):
    id: uuid.UUID
    slug: str
    name: str
    timezone: str
    address: str | None
    phone: str | None


class BookingCourtOut(BaseModel):
    id: uuid.UUID
    name: str
    sport: str


class BookingOut(BaseModel):
    id: uuid.UUID
    reference: str
    status: BookingStatus
    facility: BookingFacilityOut
    court: BookingCourtOut
    starts_at: datetime
    ends_at: datetime
    # Facility-local, "YYYY-MM-DDTHH:MM".
    starts_local: str
    ends_local: str
    slot_minutes: int
    slot_count: int
    price_minor: int
    currency: str
    price_lines: list[PriceLineOut]
    cancellation_policy: list[PolicyTier]
    hold_expires_at: datetime | None
    # Lets the client run a countdown that ignores its own clock skew.
    server_now: datetime
    confirmed_at: datetime | None
    cancelled_at: datetime | None
    cancelled_by_facility: bool
    cancel_reason: str | None
    refund_due_minor: int | None
    # For a confirmed upcoming booking: can it be cancelled now, and what would come back.
    can_cancel: bool
    refund_if_cancelled_minor: int | None
    refund_if_cancelled_percent: int | None
    # Held bookings: the player must accept the current waiver before confirming.
    waiver_version: str | None
    waiver_accepted: bool


class BookingPage(BaseModel):
    items: list[BookingOut]
    total: int


# ------------------------------------------------------------------ facility side


class ScheduleBookingOut(BaseModel):
    id: uuid.UUID
    reference: str
    status: BookingStatus
    court_id: uuid.UUID
    starts_at: datetime
    ends_at: datetime
    start_local: str
    end_local: str
    player_name: str
    # Staff never see prices: null for them.
    price_minor: int | None
    hold_expires_at: datetime | None
    cancelled_by_facility: bool
    cancel_reason: str | None
    refund_due_minor: int | None


class ScheduleSlotOut(BaseModel):
    start: datetime
    end: datetime
    start_local: str
    end_local: str
    status: SlotStatus
    booking_id: uuid.UUID | None


class ScheduleCourtOut(BaseModel):
    court_id: uuid.UUID
    name: str
    sport: str
    slots: list[ScheduleSlotOut]


class FacilityScheduleOut(BaseModel):
    date: date
    timezone: str
    currency: str
    closed_reason: str | None
    courts: list[ScheduleCourtOut]
    # Every booking touching the day: live holds, confirmed and cancelled.
    bookings: list[ScheduleBookingOut]


class FacilityCancelIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # Shown to the player in the cancellation email.
    reason: Reason


Scope = Literal["upcoming", "history"]
