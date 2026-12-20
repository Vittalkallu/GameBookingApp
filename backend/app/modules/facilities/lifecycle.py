"""Facility review lifecycle and the full facility view (which needs courts and pricing).

    draft ──submit──▶ pending_review ──approve──▶ approved ◀──reinstate── suspended
      ▲                 │    │                       └──────suspend──────────▲
      └────withdraw─────┘    └──reject──▶ rejected ──submit──▶ pending_review

Submitting requires the readiness checklist to pass. Being approved is necessary but not
sufficient for appearing in search: an active facility membership is also required (Phase 4).
"""

from __future__ import annotations

import uuid

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.clock import utcnow
from app.core.config import Settings
from app.core.errors import Conflict
from app.modules.audit.service import record as audit
from app.modules.courts import service as courts
from app.modules.facilities import service as facilities
from app.modules.facilities.models import Facility, FacilityRole, FacilityStatus
from app.modules.facilities.schemas import (
    AdminFacilityOut,
    FacilityOut,
    MemberOut,
    ReadinessIssue,
)
from app.modules.notifications.service import enqueue_email
from app.modules.pricing import service as pricing
from app.modules.users.service import active_owner_emails


async def readiness(session: AsyncSession, facility: Facility) -> list[ReadinessIssue]:
    issues: list[ReadinessIssue] = []

    def need(code: str, message: str) -> None:
        issues.append(ReadinessIssue(code=code, message=message))

    if not all((facility.address_line1, facility.city, facility.state, facility.postal_code)):
        need("address", "Add the full street address.")
    if not (facility.phone or facility.contact_email):
        need("contact", "Add a phone number or contact email for players.")
    if len(facility.description.strip()) < 20:
        need("description", "Add a short description (at least 20 characters).")
    live_courts = [c for c in await courts.list_courts(session, facility.id) if c.is_active]
    if not live_courts:
        need("courts", "Add at least one active court.")
    hours = await courts.hours_by_weekday(session, facility.id)
    if not any(hours.values()):
        need("hours", "Set your weekly opening hours.")
    unpriced = await pricing.unpriced_court_names(session, facility)
    if unpriced:
        more = "…" if len(unpriced) > 5 else ""
        need(
            "pricing",
            "Set a default hourly rate, or a rate for each court "
            f"(missing: {', '.join(unpriced[:5])}{more}).",
        )
    elif not live_courts and facility.default_hourly_rate_minor is None:
        need("pricing", "Set a default hourly rate.")
    return issues


async def facility_out(
    session: AsyncSession,
    settings: Settings,
    facility: Facility,
    *,
    viewer_id: uuid.UUID | None,
) -> FacilityOut:
    photos = await facilities.list_photos(session, facility.id)
    role = await facilities.member_role(session, facility.id, viewer_id) if viewer_id else None
    return FacilityOut(
        id=facility.id,
        name=facility.name,
        slug=facility.slug,
        status=facility.status,
        status_reason=facility.status_reason,
        timezone=facility.timezone,
        description=facility.description,
        phone=facility.phone,
        contact_email=facility.contact_email,
        website=facility.website,
        address_line1=facility.address_line1,
        address_line2=facility.address_line2,
        city=facility.city,
        state=facility.state,
        postal_code=facility.postal_code,
        country=facility.country,
        latitude=facility.latitude,
        longitude=facility.longitude,
        amenities=sorted(facility.amenities),
        sports=await courts.active_sports(session, facility.id),
        default_slot_minutes=facility.default_slot_minutes,
        default_hourly_rate_minor=facility.default_hourly_rate_minor,
        currency=facility.currency,
        photos=[facilities.photo_out(settings, p) for p in photos],
        submitted_at=facility.submitted_at,
        reviewed_at=facility.reviewed_at,
        created_at=facility.created_at,
        my_role=role,
        readiness=await readiness(session, facility),
    )


async def admin_facility_out(
    session: AsyncSession, settings: Settings, facility: Facility, viewer_id: uuid.UUID
) -> AdminFacilityOut:
    base = await facility_out(session, settings, facility, viewer_id=viewer_id)
    managers = await facilities.manager_contacts(session, facility.id)
    return AdminFacilityOut(
        **base.model_dump(),
        managers=[
            MemberOut(
                user_id=m.id,
                full_name=m.full_name,
                email=m.email,
                role=FacilityRole.MANAGER,
                joined_at=m.created_at,
            )
            for m in managers
        ],
    )


# ------------------------------------------------------------------ transitions


def _bad_transition(facility: Facility, action: str) -> Conflict:
    return Conflict(
        f"A facility that is {facility.status.value.replace('_', ' ')} can't be {action}.",
        code="invalid_status_transition",
    )


async def _set_status(
    session: AsyncSession,
    facility: Facility,
    new: FacilityStatus,
    *,
    actor_id: uuid.UUID,
    action: str,
    reason: str | None = None,
) -> None:
    before = {"status": facility.status.value}
    facility.status = new
    facility.status_reason = reason
    await audit(
        session,
        actor_id=actor_id,
        action=action,
        entity_type="facility",
        entity_id=facility.id,
        facility_id=facility.id,
        before=before,
        after={"status": new.value, **({"reason": reason} if reason else {})},
    )


async def _email_managers(
    session: AsyncSession, settings: Settings, facility: Facility, template: str, **extra: str
) -> None:
    for manager in await facilities.manager_contacts(session, facility.id):
        await enqueue_email(
            session,
            to=manager.email,
            template=template,
            context={
                "name": manager.full_name,
                "facility": facility.name,
                "url": f"{settings.app_base_url}/manage/{facility.id}",
                **extra,
            },
        )


async def submit(
    session: AsyncSession, settings: Settings, facility: Facility, actor_id: uuid.UUID
) -> None:
    if facility.status not in (FacilityStatus.DRAFT, FacilityStatus.REJECTED):
        raise _bad_transition(facility, "submitted for review")
    issues = await readiness(session, facility)
    if issues:
        raise Conflict(
            "Finish setting up your facility before submitting it.",
            code="facility_not_ready",
            details=[i.model_dump() for i in issues],
        )
    facility.submitted_at = utcnow()
    await _set_status(
        session,
        facility,
        FacilityStatus.PENDING_REVIEW,
        actor_id=actor_id,
        action="facility.submitted",
    )
    for email in await active_owner_emails(session):
        await enqueue_email(
            session,
            to=email,
            template="facility_submitted",
            context={
                "facility": facility.name,
                "city": f"{facility.city}, {facility.state}",
                "url": f"{settings.app_base_url}/admin/facilities/{facility.id}",
            },
        )


async def withdraw(session: AsyncSession, facility: Facility, actor_id: uuid.UUID) -> None:
    if facility.status != FacilityStatus.PENDING_REVIEW:
        raise _bad_transition(facility, "withdrawn")
    await _set_status(
        session, facility, FacilityStatus.DRAFT, actor_id=actor_id, action="facility.withdrawn"
    )


async def approve(
    session: AsyncSession, settings: Settings, facility: Facility, owner_id: uuid.UUID
) -> None:
    if facility.status != FacilityStatus.PENDING_REVIEW:
        raise _bad_transition(facility, "approved")
    facility.reviewed_at = utcnow()
    facility.reviewed_by = owner_id
    await _set_status(
        session, facility, FacilityStatus.APPROVED, actor_id=owner_id, action="facility.approved"
    )
    await _email_managers(session, settings, facility, "facility_approved")


async def reject(
    session: AsyncSession, settings: Settings, facility: Facility, owner_id: uuid.UUID, reason: str
) -> None:
    if facility.status != FacilityStatus.PENDING_REVIEW:
        raise _bad_transition(facility, "rejected")
    facility.reviewed_at = utcnow()
    facility.reviewed_by = owner_id
    await _set_status(
        session,
        facility,
        FacilityStatus.REJECTED,
        actor_id=owner_id,
        action="facility.rejected",
        reason=reason,
    )
    await _email_managers(session, settings, facility, "facility_rejected", reason=reason)


async def suspend(
    session: AsyncSession, settings: Settings, facility: Facility, owner_id: uuid.UUID, reason: str
) -> None:
    if facility.status != FacilityStatus.APPROVED:
        raise _bad_transition(facility, "suspended")
    await _set_status(
        session,
        facility,
        FacilityStatus.SUSPENDED,
        actor_id=owner_id,
        action="facility.suspended",
        reason=reason,
    )
    await _email_managers(session, settings, facility, "facility_suspended", reason=reason)


async def reinstate(
    session: AsyncSession, settings: Settings, facility: Facility, owner_id: uuid.UUID
) -> None:
    if facility.status != FacilityStatus.SUSPENDED:
        raise _bad_transition(facility, "reinstated")
    await _set_status(
        session, facility, FacilityStatus.APPROVED, actor_id=owner_id, action="facility.reinstated"
    )
    await _email_managers(session, settings, facility, "facility_reinstated")
