from __future__ import annotations

import uuid
from datetime import date, datetime

from pydantic import BaseModel

from app.modules.bookings.schemas import PolicyTier
from app.modules.courts.schemas import WeeklyHoursOut
from app.modules.facilities.schemas import PhotoOut


class NextSlotOut(BaseModel):
    start: datetime
    start_local: str
    # Cheapest open court at that time, and how many courts are open then.
    price_minor: int
    courts_open: int


class SearchAvailabilityOut(BaseModel):
    date: date
    open_slots: int
    from_price_minor: int | None
    next_slots: list[NextSlotOut]


class SearchResultOut(BaseModel):
    id: uuid.UUID
    slug: str
    name: str
    city: str | None
    state: str | None
    latitude: float | None
    longitude: float | None
    distance_miles: float | None
    sports: list[str]
    amenities: list[str]
    cover_photo_url: str | None
    cover_photo_caption: str | None
    currency: str
    # Present when the search had a date: matching open slots that day.
    availability: SearchAvailabilityOut | None


class SearchPage(BaseModel):
    items: list[SearchResultOut]
    total: int
    limit: int
    offset: int


class PublicCourtOut(BaseModel):
    id: uuid.UUID
    name: str
    sport: str
    indoor: bool
    surface: str | None
    slot_minutes: int


class PublicClosureOut(BaseModel):
    start_date: date
    end_date: date
    reason: str


class PublicFacilityOut(BaseModel):
    id: uuid.UUID
    slug: str
    name: str
    description: str
    phone: str | None
    contact_email: str | None
    website: str | None
    address_line1: str | None
    address_line2: str | None
    city: str | None
    state: str | None
    postal_code: str | None
    latitude: float | None
    longitude: float | None
    amenities: list[str]
    sports: list[str]
    photos: list[PhotoOut]
    timezone: str
    currency: str
    courts: list[PublicCourtOut]
    hours: WeeklyHoursOut
    # Upcoming holiday closures (next 60 days).
    closures: list[PublicClosureOut]
    cancellation_policy: list[PolicyTier]
    # Facility-local today and the last bookable date.
    today: date
    last_bookable_date: date
    hold_minutes: int
