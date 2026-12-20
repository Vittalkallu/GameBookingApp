"""Facility tenancy: facilities, their team (members + invites), photos and geocode cache."""

from __future__ import annotations

import uuid
from datetime import datetime
from enum import StrEnum

from sqlalchemy import (
    ARRAY,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import CITEXT, JSONB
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


SLOT_LENGTHS = (30, 60, 90)
CURRENCY = "USD"


class Facility(UUIDPk, Timestamps, Base):
    __tablename__ = "facilities"
    __table_args__ = (
        CheckConstraint("default_slot_minutes IN (30, 60, 90)", name="slot_minutes"),
        CheckConstraint(
            "default_hourly_rate_minor IS NULL OR default_hourly_rate_minor >= 0",
            name="default_rate_nonneg",
        ),
        CheckConstraint("latitude IS NULL OR latitude BETWEEN -90 AND 90", name="latitude"),
        CheckConstraint("longitude IS NULL OR longitude BETWEEN -180 AND 180", name="longitude"),
        CheckConstraint("(latitude IS NULL) = (longitude IS NULL)", name="lat_lng_together"),
        Index("ix_facilities_status", "status"),
    )

    name: Mapped[str] = mapped_column(String(160), nullable=False)
    slug: Mapped[str] = mapped_column(String(160), unique=True, nullable=False)
    timezone: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[FacilityStatus] = mapped_column(
        str_enum(FacilityStatus, "facility_status"), default=FacilityStatus.DRAFT, nullable=False
    )

    description: Mapped[str] = mapped_column(Text, default="", server_default="", nullable=False)
    phone: Mapped[str | None] = mapped_column(String(32))
    contact_email: Mapped[str | None] = mapped_column(CITEXT)
    website: Mapped[str | None] = mapped_column(String(300))

    address_line1: Mapped[str | None] = mapped_column(String(200))
    address_line2: Mapped[str | None] = mapped_column(String(200))
    city: Mapped[str | None] = mapped_column(String(120))
    state: Mapped[str | None] = mapped_column(String(2))
    postal_code: Mapped[str | None] = mapped_column(String(10))
    country: Mapped[str] = mapped_column(
        String(2), default="US", server_default="US", nullable=False
    )
    latitude: Mapped[float | None] = mapped_column(Float)
    longitude: Mapped[float | None] = mapped_column(Float)

    amenities: Mapped[list[str]] = mapped_column(
        ARRAY(String(32)), default=list, server_default="{}", nullable=False
    )

    default_slot_minutes: Mapped[int] = mapped_column(
        Integer, default=60, server_default="60", nullable=False
    )
    # Facility-wide fallback hourly rate, in minor units of `currency`.
    default_hourly_rate_minor: Mapped[int | None] = mapped_column(Integer)
    currency: Mapped[str] = mapped_column(
        String(3), default=CURRENCY, server_default=CURRENCY, nullable=False
    )
    # Refund tiers for player cancellations (see bookings/policy.py). Bookings snapshot it.
    cancellation_policy: Mapped[list[dict[str, int]]] = mapped_column(
        JSONB,
        default=lambda: [{"min_hours_before": 24, "refund_percent": 100}],
        server_default=text('\'[{"min_hours_before": 24, "refund_percent": 100}]\'::jsonb'),
        nullable=False,
    )

    created_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    submitted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    reviewed_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    # Reason shown to managers for the latest rejection or suspension.
    status_reason: Mapped[str | None] = mapped_column(String(1000))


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


class FacilityInvite(UUIDPk, Base):
    """Emailed invitation to join a facility's team. Token stored hashed; single use."""

    __tablename__ = "facility_invites"
    __table_args__ = (
        # One open invite per email per facility (re-inviting replaces it).
        Index(
            "uq_facility_invites_open",
            "facility_id",
            "email",
            unique=True,
            postgresql_where=text("accepted_at IS NULL AND revoked_at IS NULL"),
        ),
    )

    facility_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("facilities.id", ondelete="CASCADE"), index=True, nullable=False
    )
    email: Mapped[str] = mapped_column(CITEXT, nullable=False)
    role: Mapped[FacilityRole] = mapped_column(
        str_enum(FacilityRole, "facility_role"), nullable=False
    )
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    invited_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    accepted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    accepted_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class FacilityPhoto(UUIDPk, Base):
    __tablename__ = "facility_photos"

    facility_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("facilities.id", ondelete="CASCADE"), index=True, nullable=False
    )
    storage_key: Mapped[str] = mapped_column(String(200), unique=True, nullable=False)
    content_type: Mapped[str] = mapped_column(String(32), nullable=False)
    width: Mapped[int] = mapped_column(Integer, nullable=False)
    height: Mapped[int] = mapped_column(Integer, nullable=False)
    size_bytes: Mapped[int] = mapped_column(Integer, nullable=False)
    # Used as the image's alt text.
    caption: Mapped[str] = mapped_column(String(200), default="", nullable=False)
    position: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class GeocodeCache(Base):
    """Cached geocoder results keyed by a hash of the normalised address (no raw address)."""

    __tablename__ = "geocode_cache"

    query_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    provider: Mapped[str] = mapped_column(String(32), nullable=False)
    latitude: Mapped[float | None] = mapped_column(Float)
    longitude: Mapped[float | None] = mapped_column(Float)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
