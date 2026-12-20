"""Idempotent demo data for local development: `make seed`.

Refuses to run unless APP_ENV=dev, or with `--allow-non-dev` plus a non-default DEMO_PASSWORD
(for a demo deployment such as the OpenShift sandbox). Creates demo users and three facilities
in Austin, TX (approved, pending review, draft) with courts, hours and pricing, and gives the
demo player two upcoming bookings at the approved one (priced by the real pricing engine).
All demo accounts share DEMO_PASSWORD (default below). Demo emails use example.com
(reserved for documentation); in dev, Mailpit catches anything sent to them.
"""

from __future__ import annotations

import asyncio
import os
import sys
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.clock import utcnow
from app.core.config import get_settings
from app.core.db import dispose_engine, get_sessionmaker
from app.core.security import hash_password
from app.core.tz import local_to_utc, to_local
from app.modules.bookings.models import Booking, BookingStatus
from app.modules.bookings.service import new_reference
from app.modules.courts.models import Court, OpeningHours
from app.modules.facilities.models import Facility, FacilityMember, FacilityRole, FacilityStatus
from app.modules.legal.models import LegalAcceptance, LegalDocument
from app.modules.pricing.models import DayType, PriceRule, PriceRuleKind
from app.modules.pricing.service import quote_with, rule_specs
from app.modules.users.models import PlatformRole, PlayerProfile, SkillLevel, User

DEFAULT_DEMO_PASSWORD = "courtbook-demo-pass"  # noqa: S105  (dev-only demo credential)

DEMO_USERS = [
    # email, name, owner?, profile
    ("owner@example.com", "Olivia Owner", True, None),
    (
        "player@example.com",
        "Pat Player",
        False,
        ("Austin", ["pickleball", "badminton"], SkillLevel.INTERMEDIATE),
    ),
    ("manager@example.com", "Morgan Manager", False, None),
    ("staff@example.com", "Sam Staff", False, None),
]


async def _ensure_user(
    session: AsyncSession, email: str, name: str, owner: bool, password: str
) -> tuple[User, bool]:
    user = await session.scalar(select(User).where(User.email == email))
    if user is not None:
        return user, False
    user = User(
        email=email,
        full_name=name,
        password_hash=hash_password(password),
        date_of_birth=date(1990, 6, 15),
        email_verified_at=utcnow(),
        password_changed_at=utcnow(),
        platform_role=PlatformRole.OWNER if owner else None,
    )
    session.add(user)
    await session.flush()
    for doc in (await session.scalars(select(LegalDocument))).all():
        session.add(LegalAcceptance(user_id=user.id, document_id=doc.id))
    return user, True


@dataclass
class DemoFacility:
    slug: str
    name: str
    status: FacilityStatus
    description: str
    address: tuple[str, str, str, str]  # line1, city, state, zip
    coords: tuple[float, float]
    courts: list[tuple[str, str, int | None]]  # name, sport, court rate (cents/hour)
    default_rate: int
    weekday_hours: tuple[int, int]
    weekend_hours: tuple[int, int]
    amenities: list[str]
    rules: list[dict[str, object]] = field(default_factory=list)
    staff: bool = False
    cancellation_policy: list[dict[str, int]] = field(
        default_factory=lambda: [{"min_hours_before": 24, "refund_percent": 100}]
    )


DEMO_FACILITIES = [
    DemoFacility(
        slug="riverside-pickleball-club",
        name="Riverside Pickleball Club",
        status=FacilityStatus.APPROVED,
        description="Six indoor courts by the river: four pickleball, two badminton. "
        "Pro lighting, cushioned surfaces and free parking.",
        address=("1200 Riverside Dr", "Austin", "TX", "78704"),
        coords=(30.2531, -97.7395),
        courts=[
            ("Pickleball 1", "pickleball", None),
            ("Pickleball 2", "pickleball", None),
            ("Pickleball 3", "pickleball", None),
            ("Pickleball 4", "pickleball", None),
            ("Badminton A", "badminton", 2000),
            ("Badminton B", "badminton", 2000),
        ],
        default_rate=2400,
        weekday_hours=(6 * 60, 22 * 60),
        weekend_hours=(7 * 60, 21 * 60),
        amenities=["parking", "restrooms", "lights", "air_conditioning", "equipment_rental"],
        rules=[
            {"kind": PriceRuleKind.TIME_WINDOW, "label": "Weekday peak", "rate_minor": 3600,
             "start_minute": 17 * 60, "end_minute": 21 * 60, "days_of_week": [0, 1, 2, 3, 4]},
            {"kind": PriceRuleKind.DAY_TYPE, "label": "Weekend", "rate_minor": 3000,
             "day_type": DayType.WEEKEND},
            {"kind": PriceRuleKind.DATE, "label": "New Year's Day", "rate_minor": 4000,
             "on_date": date(2027, 1, 1)},
        ],
        staff=True,
        cancellation_policy=[
            {"min_hours_before": 24, "refund_percent": 100},
            {"min_hours_before": 4, "refund_percent": 50},
        ],
    ),
    DemoFacility(
        slug="eastside-badminton-academy",
        name="Eastside Badminton Academy",
        status=FacilityStatus.PENDING_REVIEW,
        description="Tournament-grade badminton hall with wooden floors and coaching lanes.",
        address=("4500 E 7th St", "Austin", "TX", "78702"),
        coords=(30.2595, -97.7012),
        courts=[("Court 1", "badminton", None), ("Court 2", "badminton", None),
                ("Court 3", "badminton", None)],
        default_rate=1800,
        weekday_hours=(7 * 60, 23 * 60),
        weekend_hours=(8 * 60, 20 * 60),
        amenities=["parking", "showers", "lockers", "pro_shop"],
    ),
    DemoFacility(
        slug="hill-country-tennis",
        name="Hill Country Tennis",
        status=FacilityStatus.DRAFT,
        description="",
        address=("", "Austin", "TX", ""),
        coords=(30.3500, -97.8000),
        courts=[],
        default_rate=0,
        weekday_hours=(0, 0),
        weekend_hours=(0, 0),
        amenities=[],
    ),
]  # fmt: skip


async def _ensure_facility(
    session: AsyncSession, demo: DemoFacility, manager: User, staff: User
) -> bool:
    if await session.scalar(select(Facility.id).where(Facility.slug == demo.slug)):
        return False
    complete = demo.status != FacilityStatus.DRAFT
    line1, city, state, zip_code = demo.address
    facility = Facility(
        slug=demo.slug,
        name=demo.name,
        timezone="America/Chicago",
        status=demo.status,
        description=demo.description,
        phone="+1 512 555 0142" if complete else None,
        contact_email=f"hello@{demo.slug}.example.com" if complete else None,
        address_line1=line1 or None,
        city=city,
        state=state,
        postal_code=zip_code or None,
        latitude=demo.coords[0] if complete else None,
        longitude=demo.coords[1] if complete else None,
        amenities=demo.amenities,
        default_hourly_rate_minor=demo.default_rate or None,
        cancellation_policy=demo.cancellation_policy,
        created_by=manager.id,
        submitted_at=utcnow() if complete else None,
        reviewed_at=utcnow() if demo.status == FacilityStatus.APPROVED else None,
    )
    session.add(facility)
    await session.flush()
    session.add(
        FacilityMember(facility_id=facility.id, user_id=manager.id, role=FacilityRole.MANAGER)
    )
    if demo.staff:
        session.add(
            FacilityMember(facility_id=facility.id, user_id=staff.id, role=FacilityRole.STAFF)
        )
    for i, (name, sport, rate) in enumerate(demo.courts):
        session.add(
            Court(
                facility_id=facility.id,
                name=name,
                sport=sport,
                hourly_rate_minor=rate,
                sort_order=i,
            )
        )
    if complete:
        for weekday in range(7):
            start, end = demo.weekend_hours if weekday >= 5 else demo.weekday_hours
            session.add(
                OpeningHours(
                    facility_id=facility.id, weekday=weekday, open_minute=start, close_minute=end
                )
            )
    for rule in demo.rules:
        session.add(PriceRule(facility_id=facility.id, **rule))
    return True


async def _ensure_bookings(session: AsyncSession, player: User) -> bool:
    """Two upcoming confirmed bookings for the demo player at Riverside (skipped if any exist)."""
    if await session.scalar(select(Booking.id).where(Booking.user_id == player.id).limit(1)):
        return False
    facility = await session.scalar(
        select(Facility).where(Facility.slug == "riverside-pickleball-club")
    )
    if facility is None:  # pragma: no cover - created by _ensure_facility
        return False
    courts = (
        await session.scalars(
            select(Court).where(Court.facility_id == facility.id).order_by(Court.sort_order)
        )
    ).all()
    specs = await rule_specs(session, facility.id)
    today = to_local(utcnow(), facility.timezone).date()
    plans = [
        (courts[0], today + timedelta(days=1), 18 * 60, 2),
        (courts[4], today + timedelta(days=3), 9 * 60, 1),
    ]
    for court, day, minute, count in plans:
        start = local_to_utc(day, minute, facility.timezone)
        lines: list[dict[str, Any]] = []
        for i in range(count):
            slot_start = start + timedelta(minutes=60 * i)
            q = quote_with(
                facility=facility, court=court, specs=specs, start=slot_start, minutes=60
            )
            if q is None:  # pragma: no cover - demo facility is fully priced
                return False
            lines.append({
                "start": slot_start.isoformat(),
                "end": (slot_start + timedelta(minutes=60)).isoformat(),
                "rate_minor": q.rate.rate_minor, "tier": q.rate.tier_name.value,
                "label": q.rate.label, "price_minor": q.price_minor,
            })  # fmt: skip
        session.add(
            Booking(
                reference=new_reference(), facility_id=facility.id, court_id=court.id,
                user_id=player.id, status=BookingStatus.CONFIRMED, starts_at=start,
                ends_at=start + timedelta(minutes=60 * count), slot_minutes=60,
                slot_count=count, price_minor=sum(x["price_minor"] for x in lines),
                currency=facility.currency, price_lines=lines,
                cancellation_policy=list(facility.cancellation_policy),
                hold_expires_at=utcnow(), confirmed_at=utcnow(),
            )
        )  # fmt: skip
    return True


async def seed() -> list[str]:
    password = os.environ.get("DEMO_PASSWORD", DEFAULT_DEMO_PASSWORD)
    created: list[str] = []
    async with get_sessionmaker()() as session:
        for email, name, owner, profile in DEMO_USERS:
            user, is_new = await _ensure_user(session, email, name, owner, password)
            if is_new:
                created.append(email)
                if profile:
                    city, sports, level = profile
                    session.add(
                        PlayerProfile(user_id=user.id, city=city, sports=sports, skill_level=level)
                    )
        await session.flush()
        manager = await session.scalar(select(User).where(User.email == "manager@example.com"))
        staff = await session.scalar(select(User).where(User.email == "staff@example.com"))
        if manager is None or staff is None:  # pragma: no cover - created just above
            raise RuntimeError("demo manager/staff accounts missing")
        for demo in DEMO_FACILITIES:
            if await _ensure_facility(session, demo, manager, staff):
                created.append(demo.name)
        await session.flush()
        player = await session.scalar(select(User).where(User.email == "player@example.com"))
        if player is not None and await _ensure_bookings(session, player):
            created.append("demo bookings")
        await session.commit()
    await dispose_engine()
    return created


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if get_settings().app_env != "dev":
        # A demo on a shared/public URL (e.g. an OpenShift sandbox) is allowed only on purpose
        # and never with the well-known default password.
        if "--allow-non-dev" not in args:
            sys.stderr.write("Refusing to seed: APP_ENV is not 'dev' (pass --allow-non-dev).\n")
            return 1
        if os.environ.get("DEMO_PASSWORD", DEFAULT_DEMO_PASSWORD) == DEFAULT_DEMO_PASSWORD:
            sys.stderr.write("Refusing to seed outside dev without a non-default DEMO_PASSWORD.\n")
            return 1
    created = asyncio.run(seed())
    sys.stdout.write(
        ("Created: " + ", ".join(created) if created else "Demo data already present.") + "\n"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
