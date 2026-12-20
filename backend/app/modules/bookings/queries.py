"""Read-only booking lookups for other modules (courts, users).

Kept separate from service.py, which imports courts/pricing/facilities, so those modules can
use these without a circular import.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import ColumnElement, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.clock import utcnow
from app.core.errors import Conflict
from app.modules.bookings.models import ACTIVE_STATUSES, Booking, BookingStatus


def _live(now: datetime) -> ColumnElement[bool]:
    return Booking.status.in_(ACTIVE_STATUSES) & or_(
        Booking.status == BookingStatus.CONFIRMED, Booking.hold_expires_at > now
    )


async def active_references(
    session: AsyncSession,
    facility_id: uuid.UUID,
    *,
    start: datetime,
    end: datetime | None = None,
    court_id: uuid.UUID | None = None,
    limit: int = 10,
) -> tuple[int, list[str]]:
    """(count, first few references) of live bookings overlapping [start, end) on the facility
    (or one court of it). `end=None` means open-ended (anything from `start` on)."""
    now = utcnow()
    conds = [Booking.facility_id == facility_id, _live(now), Booking.ends_at > start]
    if end is not None:
        conds.append(Booking.starts_at < end)
    if court_id is not None:
        conds.append(Booking.court_id == court_id)
    total = await session.scalar(select(func.count()).where(*conds)) or 0
    refs = (
        await session.scalars(
            select(Booking.reference).where(*conds).order_by(Booking.starts_at).limit(limit)
        )
    ).all()
    return total, list(refs)


async def ensure_no_bookings(
    session: AsyncSession,
    facility_id: uuid.UUID,
    *,
    start: datetime,
    end: datetime | None = None,
    court_id: uuid.UUID | None = None,
    action: str,
) -> None:
    """Refuse a schedule change that would strand existing bookings (409 with references).

    Cancelling them with a refund is a manager decision made booking by booking, so we never
    do it implicitly.
    """
    total, refs = await active_references(
        session, facility_id, start=start, end=end, court_id=court_id
    )
    if total:
        plural = "booking" if total == 1 else "bookings"
        raise Conflict(
            f"Can't {action}: {total} {plural} would be affected ({', '.join(refs)}"
            f"{'…' if total > len(refs) else ''}). Cancel them first from the Bookings tab.",
            code="bookings_in_the_way",
            details={"count": total, "references": refs},
        )


async def upcoming_confirmed_count(session: AsyncSession, user_id: uuid.UUID) -> int:
    return (
        await session.scalar(
            select(func.count()).where(
                Booking.user_id == user_id,
                Booking.status == BookingStatus.CONFIRMED,
                Booking.ends_at > utcnow(),
            )
        )
        or 0
    )


async def release_user_holds(session: AsyncSession, user_id: uuid.UUID) -> None:
    for b in (
        await session.scalars(
            select(Booking).where(Booking.user_id == user_id, Booking.status == BookingStatus.HELD)
        )
    ).all():
        b.status = BookingStatus.RELEASED


async def export_for_user(session: AsyncSession, user_id: uuid.UUID) -> list[dict[str, Any]]:
    """The user's bookings for their data export (no other people's data)."""
    rows = (
        await session.scalars(
            select(Booking)
            .where(
                Booking.user_id == user_id,
                Booking.status.in_(
                    [BookingStatus.CONFIRMED, BookingStatus.CANCELLED, BookingStatus.HELD]
                ),
            )
            .order_by(Booking.starts_at)
        )
    ).all()
    return [
        {
            "reference": b.reference,
            "facility_id": str(b.facility_id),
            "court_id": str(b.court_id),
            "status": b.status.value,
            "starts_at": b.starts_at.isoformat(),
            "ends_at": b.ends_at.isoformat(),
            "price_minor": b.price_minor,
            "currency": b.currency,
            "cancelled_at": b.cancelled_at.isoformat() if b.cancelled_at else None,
            "refund_due_minor": b.refund_due_minor,
        }
        for b in rows
    ]
