"""Courts and their schedule: weekly opening hours, holiday closures, maintenance blocks.

Opening hours and closures are facility-local wall-clock values (minutes since midnight, local
dates). Maintenance blocks are absolute instants (UTC).
"""

from __future__ import annotations

import uuid
from datetime import date, datetime

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    SmallInteger,
    String,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.core.catalog import SPORTS
from app.core.db import Base, Timestamps, UUIDPk


class Court(UUIDPk, Timestamps, Base):
    __tablename__ = "courts"
    __table_args__ = (
        CheckConstraint(
            "slot_minutes IS NULL OR slot_minutes IN (30, 60, 90)", name="slot_minutes"
        ),
        CheckConstraint("hourly_rate_minor IS NULL OR hourly_rate_minor >= 0", name="rate_nonneg"),
        CheckConstraint("sport IN (" + ", ".join(f"'{s}'" for s in SPORTS) + ")", name="sport"),
        # Names are unique among a facility's live (not archived) courts.
        Index(
            "uq_courts_facility_name",
            "facility_id",
            func.lower(text("name")),
            unique=True,
            postgresql_where=text("archived_at IS NULL"),
        ),
    )

    facility_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("facilities.id", ondelete="CASCADE"), index=True, nullable=False
    )
    name: Mapped[str] = mapped_column(String(80), nullable=False)
    sport: Mapped[str] = mapped_column(String(32), nullable=False)
    indoor: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    surface: Mapped[str | None] = mapped_column(String(60))
    # Overrides the facility's default slot length when set.
    slot_minutes: Mapped[int | None] = mapped_column(Integer)
    # Court base hourly rate (pricing tier "court base"), minor units of the facility currency.
    hourly_rate_minor: Mapped[int | None] = mapped_column(Integer)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    sort_order: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    # Courts are archived, never deleted, so future bookings keep a valid reference.
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class OpeningHours(UUIDPk, Base):
    """One open interval on one weekday. A day can have several (e.g. 06:00-12:00, 14:00-22:00)."""

    __tablename__ = "facility_hours"
    __table_args__ = (
        CheckConstraint("weekday BETWEEN 0 AND 6", name="weekday"),
        CheckConstraint(
            "open_minute >= 0 AND open_minute < close_minute AND close_minute <= 1440",
            name="interval",
        ),
    )

    facility_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("facilities.id", ondelete="CASCADE"), index=True, nullable=False
    )
    # ISO weekday minus one: 0 = Monday … 6 = Sunday.
    weekday: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    open_minute: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    close_minute: Mapped[int] = mapped_column(SmallInteger, nullable=False)


class Closure(UUIDPk, Base):
    """Whole-facility closure for one or more local dates (holidays, events)."""

    __tablename__ = "facility_closures"
    __table_args__ = (CheckConstraint("end_date >= start_date", name="dates"),)

    facility_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("facilities.id", ondelete="CASCADE"), index=True, nullable=False
    )
    start_date: Mapped[date] = mapped_column(Date, nullable=False)
    end_date: Mapped[date] = mapped_column(Date, nullable=False)
    reason: Mapped[str] = mapped_column(String(200), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class MaintenanceBlock(UUIDPk, Base):
    """A court (or, with court_id NULL, every court) is unavailable between two instants."""

    __tablename__ = "court_blocks"
    __table_args__ = (
        CheckConstraint("ends_at > starts_at", name="range"),
        Index("ix_court_blocks_facility_range", "facility_id", "starts_at", "ends_at"),
    )

    facility_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("facilities.id", ondelete="CASCADE"), nullable=False
    )
    court_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("courts.id", ondelete="CASCADE"), index=True
    )
    starts_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    ends_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    reason: Mapped[str] = mapped_column(String(200), nullable=False)
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
