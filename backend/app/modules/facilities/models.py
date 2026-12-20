"""Facility tenancy core. Phase 1 defines only what role checks need; Phase 2 extends it."""

from __future__ import annotations

import uuid
from datetime import datetime
from enum import StrEnum

from sqlalchemy import DateTime, ForeignKey, String, func
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base, Timestamps, UUIDPk
from app.modules.users.models import str_enum


class FacilityStatus(StrEnum):
    DRAFT = "draft"
    PENDING_REVIEW = "pending_review"
    APPROVED = "approved"
    REJECTED = "rejected"
    SUSPENDED = "suspended"


class FacilityRole(StrEnum):
    MANAGER = "manager"
    STAFF = "staff"


class Facility(UUIDPk, Timestamps, Base):
    __tablename__ = "facilities"

    name: Mapped[str] = mapped_column(String(160), nullable=False)
    slug: Mapped[str] = mapped_column(String(160), unique=True, nullable=False)
    timezone: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[FacilityStatus] = mapped_column(
        str_enum(FacilityStatus, "facility_status"), default=FacilityStatus.DRAFT, nullable=False
    )


class FacilityMember(Base):
    __tablename__ = "facility_members"

    facility_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("facilities.id", ondelete="CASCADE"), primary_key=True
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), primary_key=True, index=True
    )
    role: Mapped[FacilityRole] = mapped_column(
        str_enum(FacilityRole, "facility_role"), nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
