"""Bookings. One row covers 1-3 back-to-back slots on one court.

No double booking is enforced by PostgreSQL itself: an exclusion constraint forbids two
*active* bookings (held or confirmed) on the same court with overlapping time ranges. The
application checks first so it can explain the problem, but the constraint is the guarantee.

A hold whose `hold_expires_at` has passed no longer blocks anyone in the application's view;
the row is flipped to `expired` by the sweep job, or on the spot by whoever wants the slot
(see service.expire_stale_holds), before the constraint is relied on.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from enum import StrEnum
from typing import Any

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, ExcludeConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base, Timestamps, UUIDPk
from app.modules.users.models import str_enum


class BookingStatus(StrEnum):
    HELD = "held"  # selected, checkout in progress, blocks the slot until hold_expires_at
    CONFIRMED = "confirmed"
    CANCELLED = "cancelled"  # a confirmed booking cancelled by the player or the facility
    EXPIRED = "expired"  # a hold that ran out
    RELEASED = "released"  # a hold the player let go


ACTIVE_STATUSES = (BookingStatus.HELD, BookingStatus.CONFIRMED)
_ACTIVE_SQL = "status IN ('held', 'confirmed')"


class Booking(UUIDPk, Timestamps, Base):
    __tablename__ = "bookings"
    __table_args__ = (
        ExcludeConstraint(
            ("court_id", "="),
            (text("tstzrange(starts_at, ends_at, '[)')"), "&&"),
            using="gist",
            where=text(_ACTIVE_SQL),
            name="ex_bookings_no_double_booking",
        ),
        CheckConstraint("ends_at > starts_at", name="range"),
        CheckConstraint("price_minor >= 0", name="price_nonneg"),
        CheckConstraint("slot_count BETWEEN 1 AND 3", name="slot_count"),
        CheckConstraint(
            "refund_due_minor IS NULL OR "
            "(refund_due_minor >= 0 AND refund_due_minor <= price_minor)",
            name="refund_range",
        ),
        CheckConstraint("status <> 'held' OR hold_expires_at IS NOT NULL", name="hold_expiry"),
        Index("ix_bookings_facility_start", "facility_id", "starts_at"),
        Index("ix_bookings_user_start", "user_id", "starts_at"),
        Index(
            "ix_bookings_open_holds",
            "hold_expires_at",
            postgresql_where=text("status = 'held'"),
        ),
    )

    # Short code players quote at the desk and in emails, e.g. "CB-7K3P9QXM".
    reference: Mapped[str] = mapped_column(String(16), unique=True, nullable=False)
    facility_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("facilities.id", ondelete="RESTRICT"), nullable=False
    )
    court_id: Mapped[uuid.UUID] = mapped_column(
        # Lookups by court use the exclusion constraint's GiST index (court_id first).
        ForeignKey("courts.id", ondelete="RESTRICT"),
        nullable=False,
    )
    # Accounts are anonymised, never deleted, so bookings always keep their user.
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    status: Mapped[BookingStatus] = mapped_column(
        str_enum(BookingStatus, "booking_status"), nullable=False
    )
    starts_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    ends_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    slot_minutes: Mapped[int] = mapped_column(Integer, nullable=False)
    slot_count: Mapped[int] = mapped_column(Integer, nullable=False)

    # Price snapshot taken when the slot was held. Later rule changes never alter it.
    price_minor: Mapped[int] = mapped_column(Integer, nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    # One entry per slot: start (UTC ISO), rate_minor, tier, label, price_minor.
    price_lines: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, nullable=False)
    # The facility's cancellation tiers at booking time (what the player agreed to).
    cancellation_policy: Mapped[list[dict[str, int]]] = mapped_column(JSONB, nullable=False)

    hold_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    cancelled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    cancelled_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    cancelled_by_facility: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="false", nullable=False
    )
    cancel_reason: Mapped[str | None] = mapped_column(String(500))
    # Amount owed back to the player after a cancellation. Money moves in Phase 4 (payments).
    refund_due_minor: Mapped[int | None] = mapped_column(Integer)
