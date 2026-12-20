"""Booking rules: holds, confirmation (payments stubbed until Phase 4), cancellation.

Lifecycle:
    hold ──confirm──▶ confirmed ──cancel (player: policy refund | facility: full)──▶ cancelled
      ├──release──▶ released
      └──10 min──▶ expired ──confirm, if the slots are still free──▶ confirmed

The server prices every booking (Phase 2 rules, at hold time) and stores the result; nothing
the client sends about money is trusted. Double booking is impossible because of the
`ex_bookings_no_double_booking` exclusion constraint; the checks here exist to give clear
errors, and a constraint violation still maps to a friendly 409.
"""

from __future__ import annotations

import secrets
import uuid
from datetime import UTC, date, datetime, timedelta
from itertools import pairwise
from typing import Any

import structlog
from sqlalchemy import func, select, text, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.clock import utcnow
from app.core.config import Settings
from app.core.errors import BadRequest, Conflict, Forbidden, NotFound
from app.core.tz import to_local
from app.core.validators import MIN_AGE_YEARS, age_on
from app.modules.audit.service import record as audit
from app.modules.bookings import policy
from app.modules.bookings.availability import (
    DayContext,
    SlotState,
    SlotStatus,
    end_label,
    load_day,
    local_hhmm,
    slot_minutes_for,
)
from app.modules.bookings.models import Booking, BookingStatus
from app.modules.bookings.schemas import (
    MAX_SLOTS_PER_BOOKING,
    AvailabilityOut,
    BookingCourtOut,
    BookingFacilityOut,
    BookingOut,
    CourtAvailabilityOut,
    FacilityScheduleOut,
    PolicyTier,
    PriceLineOut,
    ScheduleBookingOut,
    ScheduleCourtOut,
    ScheduleSlotOut,
    Scope,
    SlotOut,
)
from app.modules.courts import service as courts
from app.modules.courts.models import Court
from app.modules.facilities import service as facilities
from app.modules.facilities.models import Facility
from app.modules.legal.models import LegalKind
from app.modules.legal.service import current_document, pending_kinds
from app.modules.notifications.service import enqueue_email
from app.modules.users.models import User

log = structlog.get_logger(__name__)

REFERENCE_ALPHABET = "23456789ABCDEFGHJKMNPQRSTVWXYZ"  # no 0/O, 1/I/L, U
NO_DOUBLE_BOOKING = "ex_bookings_no_double_booking"


def new_reference() -> str:
    return "CB-" + "".join(secrets.choice(REFERENCE_ALPHABET) for _ in range(8))


# ------------------------------------------------------------------ helpers


def local_today(facility: Facility) -> date:
    return to_local(utcnow(), facility.timezone).date()


def check_bookable_day(facility: Facility, day: date, settings: Settings) -> None:
    today = local_today(facility)
    if day < today:
        raise BadRequest("That date has passed.", code="date_in_past")
    if day > today + timedelta(days=settings.booking_horizon_days):
        raise BadRequest(
            f"Bookings open {settings.booking_horizon_days} days ahead. Pick an earlier date.",
            code="date_too_far",
        )


def _money(minor: int, currency: str) -> str:
    sign = "$" if currency == "USD" else f"{currency} "
    return f"{sign}{minor // 100:,}.{minor % 100:02d}"


def _when(b: Booking, tz: str) -> str:
    start, end = to_local(b.starts_at, tz), to_local(b.ends_at, tz)
    return f"{start:%a, %b %-d, %Y, %-I:%M %p} to {end:%-I:%M %p}"


def _local_iso(value: datetime, tz: str) -> str:
    return to_local(value, tz).strftime("%Y-%m-%dT%H:%M")


def _address(f: Facility) -> str | None:
    if not f.address_line1:
        return None
    parts = [f.address_line1, f.address_line2, f.city, f"{f.state or ''} {f.postal_code or ''}"]
    return ", ".join(p.strip() for p in parts if p and p.strip())


async def check_can_book(session: AsyncSession, user: User) -> None:
    """Players must be verified adults who accepted the current terms and privacy policy.
    (Phase 4 adds: and have an active player membership.)"""
    if user.email_verified_at is None:
        raise Forbidden("Verify your email address before booking.", code="email_not_verified")
    dob = user.date_of_birth
    if dob is None:
        raise Forbidden("Add your date of birth before booking.", code="onboarding_required")
    if age_on(dob, utcnow().date()) < MIN_AGE_YEARS:
        raise Forbidden("You must be 18 or older to book.", code="underage")
    if await pending_kinds(session, user.id, (LegalKind.TERMS, LegalKind.PRIVACY)):
        raise Forbidden(
            "Accept the latest terms and privacy policy to continue.", code="legal_pending"
        )


async def expire_stale_holds(
    session: AsyncSession, *, court_id: uuid.UUID, start: datetime, end: datetime
) -> None:
    """Mark ran-out holds overlapping [start, end) on a court as expired, so the exclusion
    constraint (which only sees `status`) stops counting them.

    Takes a transaction-scoped advisory lock on the court first, so concurrent writers on one
    court queue up instead of deadlocking (sweep UPDATE + constrained INSERT in two transactions
    can lock in opposite orders). The exclusion constraint stays the double-booking guarantee;
    the lock is released at commit/rollback."""
    await session.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))"),
        {"key": f"court:{court_id}"},
    )
    await session.execute(
        update(Booking)
        .where(
            Booking.court_id == court_id,
            Booking.status == BookingStatus.HELD,
            Booking.hold_expires_at <= utcnow(),
            Booking.starts_at < end,
            Booking.ends_at > start,
        )
        .values(status=BookingStatus.EXPIRED)
        .execution_options(synchronize_session=False)
    )


def _unavailable(state: SlotState) -> Conflict:
    message = {
        SlotStatus.HELD: "Someone else is booking that time right now. Try another slot.",
        SlotStatus.BOOKED: "That time has just been booked. Try another slot.",
        SlotStatus.BLOCKED: "That time isn't available.",
        SlotStatus.PAST: "That time has already started.",
    }.get(state.status, "That time isn't available.")
    return Conflict(message, code="slot_unavailable")


def _pick_slots(ctx: DayContext, court: Court, start: datetime, count: int) -> list[SlotState]:
    """The `count` consecutive slots starting at `start`, all of which must be open."""
    states = ctx.slots(court)
    idx = next((i for i, s in enumerate(states) if s.slot.start == start), None)
    if idx is None:
        raise BadRequest("That time isn't a bookable slot on this court.", code="invalid_slot")
    chosen = states[idx : idx + count]
    if len(chosen) < count or any(a.slot.end != b.slot.start for a, b in pairwise(chosen)):
        raise BadRequest(
            "Those slots aren't back to back. Pick fewer, or another start time.",
            code="slots_not_consecutive",
        )
    for state in chosen:
        if state.status != SlotStatus.OPEN:
            raise _unavailable(state)
    return chosen


def _is_overlap(exc: IntegrityError) -> bool:
    return NO_DOUBLE_BOOKING in str(exc.orig)


# ------------------------------------------------------------------ holds


async def hold(
    session: AsyncSession,
    settings: Settings,
    user: User,
    *,
    court_id: uuid.UUID,
    start: datetime,
    slot_count: int,
) -> Booking:
    court = await courts.find_court(session, court_id)
    facility = await session.get(Facility, court.facility_id) if court else None
    if court is None or facility is None or not facilities.is_listed(facility):
        raise NotFound("Court not found.")
    if not court.is_active:
        raise Conflict("This court isn't taking bookings right now.", code="court_inactive")
    await check_can_book(session, user)
    if not 1 <= slot_count <= MAX_SLOTS_PER_BOOKING:  # pragma: no cover - schema checks
        raise BadRequest(f"Book 1 to {MAX_SLOTS_PER_BOOKING} slots at a time.")

    day = to_local(start, facility.timezone).date()
    check_bookable_day(facility, day, settings)
    ctx = await load_day(session, facility, day)
    chosen = _pick_slots(ctx, court, start, slot_count)

    now = ctx.now
    holds = await session.scalar(
        select(func.count()).where(
            Booking.user_id == user.id,
            Booking.status == BookingStatus.HELD,
            Booking.hold_expires_at > now,
        )
    )
    if (holds or 0) >= settings.max_active_holds:
        raise Conflict(
            "You have too many bookings in progress. Finish or release one first.",
            code="too_many_holds",
        )

    starts, ends = chosen[0].slot.start, chosen[-1].slot.end
    lines: list[dict[str, Any]] = []
    for s in chosen:
        if s.quote is None:  # pragma: no cover - open slots are always priced
            raise RuntimeError("open slot without a price")
        lines.append(
            {
                "start": s.slot.start.isoformat(),
                "end": s.slot.end.isoformat(),
                "rate_minor": s.quote.rate.rate_minor,
                "tier": s.quote.rate.tier_name.value,
                "label": s.quote.rate.label,
                "price_minor": s.quote.price_minor,
            }
        )
    await expire_stale_holds(session, court_id=court.id, start=starts, end=ends)
    booking = Booking(
        reference=new_reference(),
        facility_id=facility.id,
        court_id=court.id,
        user_id=user.id,
        status=BookingStatus.HELD,
        starts_at=starts,
        ends_at=ends,
        slot_minutes=slot_minutes_for(facility, court),
        slot_count=slot_count,
        price_minor=sum(line["price_minor"] for line in lines),
        currency=facility.currency,
        price_lines=lines,
        cancellation_policy=list(facility.cancellation_policy),
        hold_expires_at=now + timedelta(minutes=settings.hold_minutes),
    )
    try:
        async with session.begin_nested():
            session.add(booking)
            await session.flush()
    except IntegrityError as exc:
        if _is_overlap(exc):
            raise Conflict(
                "Someone else grabbed that time a moment ago. Try another slot.",
                code="slot_unavailable",
            ) from exc
        raise
    log.info("booking_held", booking_id=str(booking.id), facility_id=str(facility.id))
    return booking


async def get_own(
    session: AsyncSession, user: User, booking_id: uuid.UUID, *, lock: bool = False
) -> Booking:
    booking = await session.get(Booking, booking_id, with_for_update=lock)
    if booking is None or booking.user_id != user.id:
        raise NotFound("Booking not found.")
    return booking


async def release(session: AsyncSession, user: User, booking_id: uuid.UUID) -> None:
    booking = await get_own(session, user, booking_id, lock=True)
    if booking.status in (BookingStatus.RELEASED, BookingStatus.EXPIRED):
        return
    if booking.status != BookingStatus.HELD:
        raise Conflict("Only a booking in progress can be released.", code="not_held")
    booking.status = BookingStatus.RELEASED


# ------------------------------------------------------------------ confirmation


async def waiver_state(session: AsyncSession, user: User) -> tuple[str, bool]:
    doc = await current_document(session, LegalKind.WAIVER)
    pending = await pending_kinds(session, user.id, (LegalKind.WAIVER,))
    return doc.version, not pending


async def confirm(
    session: AsyncSession, settings: Settings, user: User, booking_id: uuid.UUID
) -> Booking:
    """Confirm a held booking. PAYMENTS ARE STUBBED in Phase 3: confirming stands in for a
    successful payment. Phase 4 moves this behind the payment provider and its webhook.

    An expired hold can still be confirmed if its slots are free (a payment that lands after
    the hold ran out keeps the slot if it can still be assigned); otherwise 409.
    """
    booking = await get_own(session, user, booking_id, lock=True)
    if booking.status == BookingStatus.CONFIRMED:
        return booking  # idempotent: a double-click or retry confirms once
    if booking.status not in (BookingStatus.HELD, BookingStatus.EXPIRED):
        raise Conflict("This booking can't be confirmed.", code="not_confirmable")
    facility = await facilities.get_facility(session, booking.facility_id)
    court = await session.get(Court, booking.court_id)
    if not facilities.is_listed(facility) or court is None or court.archived_at:
        raise Conflict("This facility isn't taking bookings right now.", code="not_bookable")
    await check_can_book(session, user)
    version, accepted = await waiver_state(session, user)
    if not accepted:
        raise Conflict(
            "Accept the liability waiver to confirm your booking.",
            code="waiver_required",
            details={"version": version},
        )
    now = utcnow()
    if booking.starts_at <= now:
        raise Conflict("That time has already started.", code="slot_unavailable")

    live = booking.status == BookingStatus.HELD and booking.hold_expires_at is not None
    if not (live and booking.hold_expires_at > now):  # type: ignore[operator]
        # The hold ran out. Keep the slot only if nothing else claims it now.
        if not court.is_active:
            raise _hold_lost()
        ctx = await load_day(
            session,
            facility,
            to_local(booking.starts_at, facility.timezone).date(),
            exclude_booking=booking.id,
        )
        try:
            _pick_slots(ctx, court, booking.starts_at, booking.slot_count)
        except (Conflict, BadRequest) as exc:
            raise _hold_lost() from exc
        await expire_stale_holds(
            session, court_id=court.id, start=booking.starts_at, end=booking.ends_at
        )

    try:
        async with session.begin_nested():
            booking.status = BookingStatus.CONFIRMED
            booking.confirmed_at = now
            await session.flush()
    except IntegrityError as exc:
        if _is_overlap(exc):
            raise _hold_lost() from exc
        raise
    await enqueue_email(
        session,
        to=user.email,
        template="booking_confirmed",
        context=_email_context(settings, booking, facility, court, user),
    )
    log.info("booking_confirmed", booking_id=str(booking.id), facility_id=str(facility.id))
    return booking


async def _court(session: AsyncSession, court_id: uuid.UUID) -> Court:
    """A booking's court. Courts are archived, never deleted, so it always exists."""
    court = await session.get(Court, court_id)
    if court is None:  # pragma: no cover - FK + RESTRICT
        raise RuntimeError("booking court missing")
    return court


def _hold_lost() -> Conflict:
    return Conflict(
        "Your hold ran out and that time is no longer available. Please pick another slot.",
        code="hold_expired",
    )


def _email_context(
    settings: Settings, b: Booking, facility: Facility, court: Court, user: User
) -> dict[str, Any]:
    return {
        "name": user.full_name,
        "facility": facility.name,
        "court": court.name,
        "when": _when(b, facility.timezone),
        "reference": b.reference,
        "price": _money(b.price_minor, b.currency),
        "address": _address(facility) or "",
        "url": f"{settings.app_base_url}/bookings/{b.id}",
    }


# ------------------------------------------------------------------ cancellation


def refund_preview(b: Booking, now: datetime) -> tuple[int, int] | None:
    """(percent, amount) the player would get back by cancelling now, or None if they can't."""
    if b.status != BookingStatus.CONFIRMED or b.starts_at <= now:
        return None
    pct = policy.refund_percent(b.cancellation_policy, starts_at=b.starts_at, now=now)
    return pct, policy.refund_amount(b.price_minor, pct)


async def cancel_by_player(
    session: AsyncSession, settings: Settings, user: User, booking_id: uuid.UUID
) -> Booking:
    booking = await get_own(session, user, booking_id, lock=True)
    if booking.status == BookingStatus.HELD:
        raise Conflict("Release a booking in progress instead of cancelling it.", code="not_held")
    now = utcnow()
    preview = refund_preview(booking, now)
    if preview is None:
        raise Conflict("Only upcoming confirmed bookings can be cancelled.", code="not_cancellable")
    pct, refund = preview
    booking.status = BookingStatus.CANCELLED
    booking.cancelled_at = now
    booking.cancelled_by = user.id
    booking.refund_due_minor = refund
    await audit(
        session,
        actor_id=user.id,
        action="booking.cancelled",
        entity_type="booking",
        entity_id=booking.id,
        facility_id=booking.facility_id,
        before={"status": BookingStatus.CONFIRMED.value},
        after={
            "status": BookingStatus.CANCELLED.value,
            "refund_percent": pct,
            "refund_due_minor": refund,
        },
    )
    facility = await facilities.get_facility(session, booking.facility_id)
    court = await _court(session, booking.court_id)
    await enqueue_email(
        session,
        to=user.email,
        template="booking_cancelled",
        context=_email_context(settings, booking, facility, court, user)
        | {"refund": _money(refund, booking.currency)},
    )
    return booking


async def cancel_by_facility(
    session: AsyncSession,
    settings: Settings,
    facility: Facility,
    booking_id: uuid.UUID,
    *,
    reason: str,
    actor_id: uuid.UUID,
) -> Booking:
    booking = await session.get(Booking, booking_id, with_for_update=True)
    if booking is None or booking.facility_id != facility.id:
        raise NotFound("Booking not found.")
    now = utcnow()
    if booking.status != BookingStatus.CONFIRMED or booking.ends_at <= now:
        raise Conflict(
            "Only confirmed bookings that haven't ended can be cancelled.",
            code="not_cancellable",
        )
    booking.status = BookingStatus.CANCELLED
    booking.cancelled_at = now
    booking.cancelled_by = actor_id
    booking.cancelled_by_facility = True
    booking.cancel_reason = reason
    booking.refund_due_minor = booking.price_minor  # facility cancellations refund in full
    await audit(
        session,
        actor_id=actor_id,
        action="booking.cancelled_by_facility",
        entity_type="booking",
        entity_id=booking.id,
        facility_id=facility.id,
        before={"status": BookingStatus.CONFIRMED.value},
        after={
            "status": BookingStatus.CANCELLED.value,
            "refund_percent": 100,
            "refund_due_minor": booking.price_minor,
        },
    )
    player = await session.get(User, booking.user_id)
    court = await _court(session, booking.court_id)
    if player is None:  # pragma: no cover - FK + RESTRICT
        raise RuntimeError("booking user missing")
    await enqueue_email(
        session,
        to=player.email,
        template="booking_cancelled_by_facility",
        context=_email_context(settings, booking, facility, court, player)
        | {"refund": _money(booking.price_minor, booking.currency), "reason": reason},
    )
    return booking


# ------------------------------------------------------------------ views


class _Cache:
    """Per-request lookups so lists don't re-fetch the same facility/court."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session
        self.facilities: dict[uuid.UUID, Facility] = {}
        self.courts: dict[uuid.UUID, Court] = {}

    async def facility(self, fid: uuid.UUID) -> Facility:
        if fid not in self.facilities:
            self.facilities[fid] = await facilities.get_facility(self.session, fid)
        return self.facilities[fid]

    async def court(self, cid: uuid.UUID) -> Court:
        if cid not in self.courts:
            self.courts[cid] = await _court(self.session, cid)
        return self.courts[cid]


async def booking_out(
    session: AsyncSession,
    booking: Booking,
    user: User,
    *,
    cache: _Cache | None = None,
    waiver: tuple[str, bool] | None = None,
) -> BookingOut:
    cache = cache or _Cache(session)
    f = await cache.facility(booking.facility_id)
    court = await cache.court(booking.court_id)
    tz = f.timezone
    now = utcnow()
    preview = refund_preview(booking, now)
    if booking.status == BookingStatus.HELD and waiver is None:
        waiver = await waiver_state(session, user)
    lines = []
    for line in booking.price_lines:
        start, end = datetime.fromisoformat(line["start"]), datetime.fromisoformat(line["end"])
        lines.append(
            PriceLineOut(
                start_local=local_hhmm(start, tz),
                end_local=end_label(to_local(start, tz), to_local(end, tz)),
                rate_minor=line["rate_minor"],
                label=line["label"],
                price_minor=line["price_minor"],
            )
        )
    return BookingOut(
        id=booking.id,
        reference=booking.reference,
        status=booking.status,
        facility=BookingFacilityOut(
            id=f.id, slug=f.slug, name=f.name, timezone=tz, address=_address(f), phone=f.phone
        ),
        court=BookingCourtOut(id=court.id, name=court.name, sport=court.sport),
        starts_at=booking.starts_at,
        ends_at=booking.ends_at,
        starts_local=_local_iso(booking.starts_at, tz),
        ends_local=_local_iso(booking.ends_at, tz),
        slot_minutes=booking.slot_minutes,
        slot_count=booking.slot_count,
        price_minor=booking.price_minor,
        currency=booking.currency,
        price_lines=lines,
        cancellation_policy=[PolicyTier(**t) for t in booking.cancellation_policy],
        hold_expires_at=booking.hold_expires_at if booking.status == BookingStatus.HELD else None,
        server_now=now,
        confirmed_at=booking.confirmed_at,
        cancelled_at=booking.cancelled_at,
        cancelled_by_facility=booking.cancelled_by_facility,
        cancel_reason=booking.cancel_reason,
        refund_due_minor=booking.refund_due_minor,
        can_cancel=preview is not None,
        refund_if_cancelled_percent=preview[0] if preview else None,
        refund_if_cancelled_minor=preview[1] if preview else None,
        waiver_version=waiver[0] if waiver else None,
        waiver_accepted=waiver[1] if waiver else True,
    )


async def list_mine(
    session: AsyncSession, user: User, scope: Scope, *, limit: int, offset: int
) -> tuple[list[BookingOut], int]:
    now = utcnow()
    live_hold = (Booking.status == BookingStatus.HELD) & (Booking.hold_expires_at > now)
    if scope == "upcoming":
        cond = ((Booking.status == BookingStatus.CONFIRMED) & (Booking.ends_at > now)) | live_hold
        order = Booking.starts_at.asc()
    else:
        cond = (Booking.status == BookingStatus.CANCELLED) | (
            (Booking.status == BookingStatus.CONFIRMED) & (Booking.ends_at <= now)
        )
        order = Booking.starts_at.desc()
    base = select(Booking).where(Booking.user_id == user.id, cond)
    total = await session.scalar(select(func.count()).select_from(base.subquery())) or 0
    rows = (await session.scalars(base.order_by(order).limit(limit).offset(offset))).all()
    cache = _Cache(session)
    waiver = await waiver_state(session, user)
    return [await booking_out(session, b, user, cache=cache, waiver=waiver) for b in rows], total


# ------------------------------------------------------------------ availability views


async def public_availability(
    session: AsyncSession,
    settings: Settings,
    facility: Facility,
    day: date,
    *,
    sport: str | None,
    viewer_id: uuid.UUID | None,
) -> AvailabilityOut:
    check_bookable_day(facility, day, settings)
    ctx = await load_day(session, facility, day)
    tz = facility.timezone
    out: list[CourtAvailabilityOut] = []
    for court in await courts.list_courts(session, facility.id):
        if not court.is_active or (sport and court.sport != sport):
            continue
        slots = [
            SlotOut(
                start=s.slot.start,
                end=s.slot.end,
                start_local=local_hhmm(s.slot.start, tz),
                end_local=end_label(to_local(s.slot.start, tz), to_local(s.slot.end, tz)),
                status=s.status,
                price_minor=s.price_minor,
                mine=bool(viewer_id and s.taken and s.taken.user_id == viewer_id),
            )
            for s in ctx.slots(court)
        ]
        out.append(
            CourtAvailabilityOut(
                court_id=court.id,
                name=court.name,
                sport=court.sport,
                indoor=court.indoor,
                slot_minutes=slot_minutes_for(facility, court),
                slots=slots,
            )
        )
    return AvailabilityOut(
        facility_id=facility.id,
        date=day,
        timezone=tz,
        currency=facility.currency,
        closed_reason=ctx.closure.reason if ctx.closure else None,
        hold_minutes=settings.hold_minutes,
        max_slots_per_booking=MAX_SLOTS_PER_BOOKING,
        courts=out,
    )


async def facility_schedule(
    session: AsyncSession, facility: Facility, day: date, *, show_prices: bool
) -> FacilityScheduleOut:
    ctx = await load_day(session, facility, day)
    tz = facility.timezone
    court_rows: list[ScheduleCourtOut] = []
    for court in await courts.list_courts(session, facility.id):
        court_rows.append(
            ScheduleCourtOut(
                court_id=court.id,
                name=court.name,
                sport=court.sport,
                slots=[
                    ScheduleSlotOut(
                        start=s.slot.start,
                        end=s.slot.end,
                        start_local=local_hhmm(s.slot.start, tz),
                        end_local=end_label(to_local(s.slot.start, tz), to_local(s.slot.end, tz)),
                        status=s.status,
                        booking_id=s.taken.booking_id if s.taken else None,
                    )
                    for s in ctx.slots(court)
                ],
            )
        )
    rows = (
        await session.execute(
            select(Booking, User.full_name)
            .join(User, User.id == Booking.user_id)
            .where(
                Booking.facility_id == facility.id,
                Booking.starts_at < ctx.end,
                Booking.ends_at > ctx.start,
                (
                    (Booking.status.in_([BookingStatus.CONFIRMED, BookingStatus.CANCELLED]))
                    | ((Booking.status == BookingStatus.HELD) & (Booking.hold_expires_at > ctx.now))
                ),
            )
            .order_by(Booking.starts_at)
        )
    ).all()
    bookings = [
        ScheduleBookingOut(
            id=b.id,
            reference=b.reference,
            status=b.status,
            court_id=b.court_id,
            starts_at=b.starts_at,
            ends_at=b.ends_at,
            start_local=local_hhmm(b.starts_at, tz),
            end_local=end_label(to_local(b.starts_at, tz), to_local(b.ends_at, tz)),
            player_name=name,
            price_minor=b.price_minor if show_prices else None,
            hold_expires_at=b.hold_expires_at if b.status == BookingStatus.HELD else None,
            cancelled_by_facility=b.cancelled_by_facility,
            cancel_reason=b.cancel_reason,
            refund_due_minor=b.refund_due_minor if show_prices else None,
        )
        for b, name in rows
    ]
    return FacilityScheduleOut(
        date=day,
        timezone=tz,
        currency=facility.currency,
        closed_reason=ctx.closure.reason if ctx.closure else None,
        courts=court_rows,
        bookings=bookings,
    )


# ------------------------------------------------------------------ calendar file


def _ics_escape(value: str) -> str:
    return (
        value.replace("\\", "\\\\")
        .replace(";", "\\;")
        .replace(",", "\\,")
        .replace("\r\n", "\\n")
        .replace("\n", "\\n")
    )


def _ics_time(value: datetime) -> str:
    return value.astimezone(UTC).strftime("%Y%m%dT%H%M%SZ")


async def calendar_ics(session: AsyncSession, settings: Settings, booking: Booking) -> str:
    """An iCalendar (RFC 5545) event for a confirmed booking. Times are UTC ("Z")."""
    if booking.status != BookingStatus.CONFIRMED:
        raise Conflict("Only confirmed bookings can be added to a calendar.", code="not_confirmed")
    facility = await facilities.get_facility(session, booking.facility_id)
    court = await _court(session, booking.court_id)
    z = _ics_time
    lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//CourtBook//Bookings//EN",
        "CALSCALE:GREGORIAN",
        "METHOD:PUBLISH",
        "BEGIN:VEVENT",
        f"UID:{booking.id}@courtbook",
        f"DTSTAMP:{z(utcnow())}",
        f"DTSTART:{z(booking.starts_at)}",
        f"DTEND:{z(booking.ends_at)}",
        f"SUMMARY:{_ics_escape(f'{court.name} at {facility.name}')}",
        f"LOCATION:{_ics_escape(_address(facility) or facility.name)}",
        "DESCRIPTION:"
        + _ics_escape(
            f"Booking {booking.reference}. Details: {settings.app_base_url}/bookings/{booking.id}"
        ),
        "STATUS:CONFIRMED",
        "END:VEVENT",
        "END:VCALENDAR",
    ]
    return "\r\n".join(lines) + "\r\n"


# ------------------------------------------------------------------ background job


async def expire_holds(sessionmaker: async_sessionmaker[AsyncSession]) -> int:
    """Flip ran-out holds to `expired`. Idempotent and safe to run concurrently."""
    async with sessionmaker() as session:
        result = await session.execute(
            update(Booking)
            .where(Booking.status == BookingStatus.HELD, Booking.hold_expires_at <= utcnow())
            .values(status=BookingStatus.EXPIRED)
            .execution_options(synchronize_session=False)
        )
        await session.commit()
    count = int(result.rowcount or 0)  # type: ignore[attr-defined]
    if count:
        log.info("holds_expired", count=count)
    return count
