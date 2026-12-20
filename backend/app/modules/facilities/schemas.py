from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated, Literal

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    EmailStr,
    Field,
    StringConstraints,
    model_validator,
)

from app.core.catalog import AMENITIES
from app.core.tz import is_valid_timezone
from app.core.validators import HourlyRate
from app.modules.facilities.models import FacilityRole, FacilityStatus
from app.modules.users.schemas import Phone

US_STATES = frozenset(
    [
        "AL",
        "AK",
        "AZ",
        "AR",
        "CA",
        "CO",
        "CT",
        "DE",
        "DC",
        "FL",
        "GA",
        "HI",
        "ID",
        "IL",
        "IN",
        "IA",
        "KS",
        "KY",
        "LA",
        "ME",
        "MD",
        "MA",
        "MI",
        "MN",
        "MS",
        "MO",
        "MT",
        "NE",
        "NV",
        "NH",
        "NJ",
        "NM",
        "NY",
        "NC",
        "ND",
        "OH",
        "OK",
        "OR",
        "PA",
        "RI",
        "SC",
        "SD",
        "TN",
        "TX",
        "UT",
        "VT",
        "VA",
        "WA",
        "WV",
        "WI",
        "WY",
        "PR",
    ]
)


def _check_tz(v: str) -> str:
    if not is_valid_timezone(v):
        raise ValueError("Choose a valid time zone.")
    return v


def _check_state(v: str) -> str:
    v = v.upper()
    if v not in US_STATES:
        raise ValueError("Use a two-letter US state code, e.g. TX.")
    return v


def _check_website(v: str) -> str:
    if not v.lower().startswith(("https://", "http://")):
        raise ValueError("Website must start with https:// or http://")
    return v


FacilityName = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=2, max_length=160)
]
TimeZone = Annotated[str, AfterValidator(_check_tz)]
UsState = Annotated[str, StringConstraints(strip_whitespace=True), AfterValidator(_check_state)]
PostalCode = Annotated[str, StringConstraints(strip_whitespace=True, pattern=r"^\d{5}(-\d{4})?$")]
Website = Annotated[
    str, StringConstraints(strip_whitespace=True, max_length=300), AfterValidator(_check_website)
]
Amenity = Annotated[str, StringConstraints(pattern="^(" + "|".join(AMENITIES) + ")$")]
Description = Annotated[str, StringConstraints(strip_whitespace=True, max_length=2000)]
AddressLine = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
OptionalLine = Annotated[str, StringConstraints(strip_whitespace=True, max_length=200)]
City = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
Caption = Annotated[str, StringConstraints(strip_whitespace=True, max_length=200)]
Reason = Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=1000)]


class FacilityCreateIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: FacilityName
    timezone: TimeZone


class FacilityUpdateIn(BaseModel):
    """Partial update: only fields present in the request change. Send null to clear."""

    model_config = ConfigDict(extra="forbid")

    name: FacilityName | None = None
    timezone: TimeZone | None = None
    description: Description | None = None
    phone: Phone | None = None
    contact_email: EmailStr | None = None
    website: Website | None = None
    address_line1: AddressLine | None = None
    address_line2: OptionalLine | None = None
    city: City | None = None
    state: UsState | None = None
    postal_code: PostalCode | None = None
    latitude: float | None = Field(default=None, ge=-90, le=90)
    longitude: float | None = Field(default=None, ge=-180, le=180)
    amenities: list[Amenity] | None = Field(default=None, max_length=len(AMENITIES))
    default_slot_minutes: Literal[30, 60, 90] | None = None
    default_hourly_rate_minor: HourlyRate | None = None

    @model_validator(mode="after")
    def _coords_together(self) -> FacilityUpdateIn:
        fields = self.model_fields_set
        if ("latitude" in fields) != ("longitude" in fields) or (
            (self.latitude is None) != (self.longitude is None)
        ):
            raise ValueError("Give both latitude and longitude, or neither.")
        for required in ("name", "timezone", "default_slot_minutes"):
            if required in fields and getattr(self, required) is None:
                raise ValueError(f"{required} can't be empty.")
        return self


class PhotoOut(BaseModel):
    id: uuid.UUID
    url: str
    caption: str
    width: int
    height: int
    position: int


class PhotoUpdateIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    caption: Caption


class ReadinessIssue(BaseModel):
    code: str
    message: str


class FacilityOut(BaseModel):
    id: uuid.UUID
    name: str
    slug: str
    status: FacilityStatus
    status_reason: str | None
    timezone: str
    description: str
    phone: str | None
    contact_email: str | None
    website: str | None
    address_line1: str | None
    address_line2: str | None
    city: str | None
    state: str | None
    postal_code: str | None
    country: str
    latitude: float | None
    longitude: float | None
    amenities: list[str]
    # Derived from the facility's active courts.
    sports: list[str]
    default_slot_minutes: int
    default_hourly_rate_minor: int | None
    currency: str
    photos: list[PhotoOut]
    submitted_at: datetime | None
    reviewed_at: datetime | None
    created_at: datetime
    my_role: FacilityRole | None
    # What must be fixed before the facility can be submitted for review (empty = ready).
    readiness: list[ReadinessIssue]


class FacilitySummary(BaseModel):
    id: uuid.UUID
    name: str
    status: FacilityStatus
    city: str | None
    state: str | None
    role: FacilityRole
    court_count: int


class MemberOut(BaseModel):
    user_id: uuid.UUID
    full_name: str
    email: str
    role: FacilityRole
    joined_at: datetime


class InviteOut(BaseModel):
    id: uuid.UUID
    email: str
    role: FacilityRole
    created_at: datetime
    expires_at: datetime
    expired: bool


class TeamOut(BaseModel):
    members: list[MemberOut]
    invites: list[InviteOut]


class InviteIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: EmailStr
    role: FacilityRole


class AcceptInviteIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    token: Annotated[str, StringConstraints(min_length=10, max_length=200)]


class AcceptedInviteOut(BaseModel):
    facility_id: uuid.UUID
    facility_name: str
    role: FacilityRole


# ------------------------------------------------------------------ platform owner


class ReasonIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reason: Reason


class AdminFacilityRow(BaseModel):
    id: uuid.UUID
    name: str
    status: FacilityStatus
    city: str | None
    state: str | None
    court_count: int
    submitted_at: datetime | None
    created_at: datetime


class AdminFacilityPage(BaseModel):
    items: list[AdminFacilityRow]
    total: int
    page: int
    page_size: int


class AdminFacilityOut(FacilityOut):
    managers: list[MemberOut]
