from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from app.core.validators import DateOfBirth
from app.modules.facilities.models import FacilityRole
from app.modules.legal.models import LegalKind
from app.modules.users.models import PlatformRole, SkillLevel, UserStatus

SPORTS = ("pickleball", "badminton", "tennis", "squash", "table_tennis", "padel")


class ProfileOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    phone: str | None
    city: str | None
    sports: list[str]
    skill_level: SkillLevel | None


class FacilityRoleOut(BaseModel):
    facility_id: uuid.UUID
    facility_name: str
    role: FacilityRole


class MeOut(BaseModel):
    id: uuid.UUID
    email: str
    full_name: str
    date_of_birth: date | None
    email_verified: bool
    platform_role: PlatformRole | None
    mfa_enabled: bool
    # True when the account's role requires MFA but it is not yet enrolled.
    mfa_enrollment_required: bool
    has_password: bool
    facility_roles: list[FacilityRoleOut]
    profile: ProfileOut | None
    # Legal documents whose current version this user has not accepted.
    pending_legal: list[LegalKind]
    created_at: datetime


Phone = Annotated[str, StringConstraints(strip_whitespace=True, pattern=r"^\+?[0-9 ()\-.]{7,20}$")]


class MeUpdateIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    full_name: (
        Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
        | None
    ) = None
    # Only settable while empty (e.g. accounts created via Google sign-in).
    date_of_birth: DateOfBirth | None = None


class ProfileIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    phone: Phone | None = None
    city: Annotated[str, StringConstraints(strip_whitespace=True, max_length=120)] | None = None
    sports: list[Annotated[str, StringConstraints(pattern="^(" + "|".join(SPORTS) + ")$")]] = Field(
        default_factory=list, max_length=len(SPORTS)
    )
    skill_level: SkillLevel | None = None


class DeleteAccountIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    password: str | None = Field(default=None, max_length=128)
    confirm: str = Field(pattern="^DELETE$", description='Type "DELETE" to confirm.')


class AdminUserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    email: str
    full_name: str
    status: UserStatus
    platform_role: PlatformRole | None
    email_verified_at: datetime | None
    mfa_enabled: bool
    created_at: datetime
    last_login_at: datetime | None


class AdminUserPage(BaseModel):
    items: list[AdminUserOut]
    total: int
    page: int
    page_size: int


class SuspendIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reason: Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=500)]
