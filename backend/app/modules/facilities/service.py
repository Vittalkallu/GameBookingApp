"""Facility business rules: profile, photos, geocoding and team (members + invites).

Review lifecycle (submit/approve/reject/suspend) lives in `lifecycle.py`, because it also
needs courts and pricing.
"""

from __future__ import annotations

import hashlib
import io
import re
import secrets
import uuid
import warnings
from dataclasses import dataclass
from datetime import timedelta

import anyio
from PIL import Image, ImageOps, UnidentifiedImageError
from sqlalchemy import ColumnElement, func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.adapters.geocoding import Geocoder
from app.adapters.storage import Storage
from app.core.clock import utcnow
from app.core.config import Settings
from app.core.errors import BadRequest, Conflict, Forbidden, NotFound
from app.core.security import hash_token, new_opaque_token
from app.modules.audit.service import record as audit
from app.modules.facilities.models import (
    Facility,
    FacilityInvite,
    FacilityMember,
    FacilityPhoto,
    FacilityRole,
    FacilityStatus,
    GeocodeCache,
)
from app.modules.facilities.schemas import (
    AcceptedInviteOut,
    FacilityCreateIn,
    FacilityUpdateIn,
    InviteOut,
    MemberOut,
    PhotoOut,
    TeamOut,
)
from app.modules.notifications.service import enqueue_email
from app.modules.users.models import User, UserStatus

MAX_FACILITIES_PER_USER = 10
GEOCODED_FIELDS = ("address_line1", "city", "state", "postal_code")
# "facility.updated" records only changed field names (contact details stay out of the audit
# log); pricing fields are also recorded with before/after values.
PRICING_FIELDS = ("default_hourly_rate_minor",)


# ------------------------------------------------------------------ lookups


async def get_facility(
    session: AsyncSession, facility_id: uuid.UUID, *, lock: bool = False
) -> Facility:
    facility = await session.get(Facility, facility_id, with_for_update=lock)
    if facility is None:
        raise NotFound("Facility not found.")
    return facility


def listed_clause() -> ColumnElement[bool]:
    """SQL condition for facilities players can find and book.

    Approved only (suspended facilities disappear, but their existing bookings are honoured).
    Phase 4 adds "and has an active facility membership" here, in one place.
    """
    return Facility.status == FacilityStatus.APPROVED


def is_listed(facility: Facility) -> bool:
    return facility.status == FacilityStatus.APPROVED


async def get_listed_facility(session: AsyncSession, slug: str) -> Facility:
    facility = await session.scalar(select(Facility).where(Facility.slug == slug, listed_clause()))
    if facility is None:
        raise NotFound("Facility not found.")
    return facility


async def set_cancellation_policy(
    session: AsyncSession, facility: Facility, tiers: list[dict[str, int]], actor_id: uuid.UUID
) -> None:
    """Replace the refund tiers. Existing bookings keep the policy they were made under."""
    before = facility.cancellation_policy
    if before == tiers:
        return
    facility.cancellation_policy = tiers
    await audit(
        session,
        actor_id=actor_id,
        action="policy.cancellation_changed",
        entity_type="facility",
        entity_id=facility.id,
        facility_id=facility.id,
        before={"tiers": before},
        after={"tiers": tiers},
    )


async def my_facilities(
    session: AsyncSession, user_id: uuid.UUID
) -> list[tuple[Facility, FacilityRole]]:
    rows = (
        await session.execute(
            select(Facility, FacilityMember.role)
            .join(FacilityMember, FacilityMember.facility_id == Facility.id)
            .where(FacilityMember.user_id == user_id)
            .order_by(Facility.name)
        )
    ).all()
    return [(r[0], r[1]) for r in rows]


async def member_role(
    session: AsyncSession, facility_id: uuid.UUID, user_id: uuid.UUID
) -> FacilityRole | None:
    return await session.scalar(
        select(FacilityMember.role).where(
            FacilityMember.facility_id == facility_id, FacilityMember.user_id == user_id
        )
    )


async def manager_contacts(session: AsyncSession, facility_id: uuid.UUID) -> list[User]:
    return list(
        (
            await session.scalars(
                select(User)
                .join(FacilityMember, FacilityMember.user_id == User.id)
                .where(
                    FacilityMember.facility_id == facility_id,
                    FacilityMember.role == FacilityRole.MANAGER,
                    User.status == UserStatus.ACTIVE,
                )
                .order_by(User.full_name)
            )
        ).all()
    )


# ------------------------------------------------------------------ create / update


def slugify(name: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:60].strip("-")
    return slug or "facility"


async def _unique_slug(session: AsyncSession, name: str) -> str:
    base = slugify(name)
    slug = base
    while await session.scalar(select(func.count()).where(Facility.slug == slug)):
        slug = f"{base}-{secrets.token_hex(3)}"
    return slug


async def create_facility(session: AsyncSession, user: User, data: FacilityCreateIn) -> Facility:
    owned = await session.scalar(select(func.count()).where(Facility.created_by == user.id))
    if (owned or 0) >= MAX_FACILITIES_PER_USER:
        raise Conflict(
            f"You can register up to {MAX_FACILITIES_PER_USER} facilities.",
            code="facility_limit",
        )
    facility = Facility(
        name=data.name,
        slug=await _unique_slug(session, data.name),
        timezone=data.timezone,
        status=FacilityStatus.DRAFT,
        created_by=user.id,
        amenities=[],
    )
    session.add(facility)
    await session.flush()
    session.add(FacilityMember(facility_id=facility.id, user_id=user.id, role=FacilityRole.MANAGER))
    await audit(
        session,
        actor_id=user.id,
        action="facility.created",
        entity_type="facility",
        entity_id=facility.id,
        facility_id=facility.id,
    )
    return facility


async def update_facility(
    session: AsyncSession,
    facility: Facility,
    data: FacilityUpdateIn,
    *,
    actor_id: uuid.UUID,
    geocoder: Geocoder,
) -> None:
    changes = data.model_dump(exclude_unset=True)
    changed = [k for k, v in changes.items() if getattr(facility, k) != v]
    if not changed:
        return
    before_pricing = {k: getattr(facility, k) for k in PRICING_FIELDS if k in changed}
    for key in changed:
        setattr(facility, key, changes[key])

    address_changed = any(k in changed for k in GEOCODED_FIELDS)
    coords_given = "latitude" in changes
    if address_changed and not coords_given:
        # Old coordinates belong to the old address.
        facility.latitude = facility.longitude = None
        point = await geocode_facility(session, geocoder, facility)
        if point is not None:
            facility.latitude, facility.longitude = point

    await audit(
        session,
        actor_id=actor_id,
        action="facility.updated",
        entity_type="facility",
        entity_id=facility.id,
        facility_id=facility.id,
        after={"fields": sorted(changed)},
    )
    if before_pricing:
        await audit(
            session,
            actor_id=actor_id,
            action="pricing.default_rate_changed",
            entity_type="facility",
            entity_id=facility.id,
            facility_id=facility.id,
            before=before_pricing,
            after={k: getattr(facility, k) for k in before_pricing},
        )


# ------------------------------------------------------------------ geocoding


def _address_text(f: Facility) -> str | None:
    parts = [f.address_line1, f.city, f.state, f.postal_code]
    if not all(parts):
        return None
    return ", ".join(p.strip() for p in parts if p) + ", USA"


async def geocode_facility(
    session: AsyncSession, geocoder: Geocoder, facility: Facility
) -> tuple[float, float] | None:
    """Coordinates for the facility's address, from cache or the geocoder. None if unknown."""
    if geocoder.name == "none":
        return None
    text = _address_text(facility)
    if text is None:
        return None
    normalised = re.sub(r"\s+", " ", text.lower())
    key = hashlib.sha256(f"{geocoder.name}|{normalised}".encode()).hexdigest()
    cached = await session.get(GeocodeCache, key)
    if cached is None:
        point = await geocoder.geocode(text)
        cached = GeocodeCache(
            query_hash=key,
            provider=geocoder.name,
            latitude=point.latitude if point else None,
            longitude=point.longitude if point else None,
        )
        session.add(cached)
    if cached.latitude is None or cached.longitude is None:
        return None
    return cached.latitude, cached.longitude


# ------------------------------------------------------------------ photos


@dataclass(frozen=True)
class ProcessedImage:
    data: bytes
    width: int
    height: int


MAX_PIXELS = 40_000_000  # decompression-bomb guard (e.g. 8000 x 5000)
MAX_EDGE = 2000
ALLOWED_FORMATS = frozenset({"JPEG", "PNG", "WEBP"})


def process_image(raw: bytes) -> ProcessedImage:
    """Validate and re-encode an uploaded image as WebP.

    Re-encoding (rather than storing the upload) strips EXIF/GPS metadata and anything hidden
    in the file, so what we serve is always a plain image we produced.
    """
    invalid = BadRequest("Upload a JPEG, PNG or WebP image.", code="invalid_image")
    too_large = BadRequest(
        "That image is too large. Use one under 40 megapixels.", code="image_too_large"
    )
    try:
        with warnings.catch_warnings():
            # Pillow warns (rather than fails) on very large images; treat that as a rejection.
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            probe_ctx = Image.open(io.BytesIO(raw))
        with probe_ctx as probe:
            if probe.format not in ALLOWED_FORMATS:
                raise invalid
            if probe.width * probe.height > MAX_PIXELS:
                raise too_large
            probe.verify()
        with Image.open(io.BytesIO(raw)) as img:
            img.load()
            oriented = ImageOps.exif_transpose(img)
            rgb = oriented.convert("RGB")
            rgb.thumbnail((MAX_EDGE, MAX_EDGE))
            out = io.BytesIO()
            rgb.save(out, "WEBP", quality=82, method=4)
            return ProcessedImage(out.getvalue(), rgb.width, rgb.height)
    except (Image.DecompressionBombWarning, Image.DecompressionBombError) as exc:
        raise too_large from exc
    except (UnidentifiedImageError, OSError, SyntaxError, ValueError) as exc:
        raise invalid from exc


def photo_url(settings: Settings, key: str) -> str:
    return f"{settings.api_prefix}/media/{key}"


def photo_out(settings: Settings, p: FacilityPhoto) -> PhotoOut:
    return PhotoOut(
        id=p.id,
        url=photo_url(settings, p.storage_key),
        caption=p.caption,
        width=p.width,
        height=p.height,
        position=p.position,
    )


async def list_photos(session: AsyncSession, facility_id: uuid.UUID) -> list[FacilityPhoto]:
    return list(
        (
            await session.scalars(
                select(FacilityPhoto)
                .where(FacilityPhoto.facility_id == facility_id)
                .order_by(FacilityPhoto.position, FacilityPhoto.created_at)
            )
        ).all()
    )


async def add_photo(
    session: AsyncSession,
    storage: Storage,
    settings: Settings,
    facility: Facility,
    raw: bytes,
    caption: str,
    actor_id: uuid.UUID,
) -> FacilityPhoto:
    count = await session.scalar(
        select(func.count()).where(FacilityPhoto.facility_id == facility.id)
    )
    if (count or 0) >= settings.max_photos_per_facility:
        raise Conflict(
            f"A facility can have up to {settings.max_photos_per_facility} photos. "
            "Delete one first.",
            code="photo_limit",
        )
    image = await anyio.to_thread.run_sync(process_image, raw)
    key = f"facilities/{facility.id.hex}/{uuid.uuid4().hex}.webp"
    max_pos = await session.scalar(
        select(func.max(FacilityPhoto.position)).where(FacilityPhoto.facility_id == facility.id)
    )
    photo = FacilityPhoto(
        id=uuid.uuid4(),
        facility_id=facility.id,
        storage_key=key,
        content_type="image/webp",
        width=image.width,
        height=image.height,
        size_bytes=len(image.data),
        caption=caption,
        position=(max_pos + 1) if max_pos is not None else 0,
    )
    await storage.put(key, image.data, "image/webp")
    session.add(photo)
    await audit(
        session,
        actor_id=actor_id,
        action="facility.photo_added",
        entity_type="facility_photo",
        entity_id=photo.id,
        facility_id=facility.id,
    )
    return photo


async def cover_photos(
    session: AsyncSession, facility_ids: list[uuid.UUID]
) -> dict[uuid.UUID, FacilityPhoto]:
    """Each facility's first photo (its cover), if it has any."""
    out: dict[uuid.UUID, FacilityPhoto] = {}
    if not facility_ids:
        return out
    rows = await session.scalars(
        select(FacilityPhoto)
        .where(FacilityPhoto.facility_id.in_(facility_ids))
        .order_by(FacilityPhoto.facility_id, FacilityPhoto.position, FacilityPhoto.created_at)
    )
    for p in rows.all():
        out.setdefault(p.facility_id, p)
    return out


async def get_photo(
    session: AsyncSession, facility_id: uuid.UUID, photo_id: uuid.UUID
) -> FacilityPhoto:
    photo = await session.get(FacilityPhoto, photo_id)
    if photo is None or photo.facility_id != facility_id:
        raise NotFound("Photo not found.")
    return photo


async def make_cover(session: AsyncSession, photo: FacilityPhoto) -> None:
    min_pos = await session.scalar(
        select(func.min(FacilityPhoto.position)).where(
            FacilityPhoto.facility_id == photo.facility_id
        )
    )
    if min_pos is not None and photo.position > min_pos:
        photo.position = min_pos - 1


async def delete_photo(
    session: AsyncSession, storage: Storage, photo: FacilityPhoto, actor_id: uuid.UUID
) -> None:
    await session.delete(photo)
    await audit(
        session,
        actor_id=actor_id,
        action="facility.photo_deleted",
        entity_type="facility_photo",
        entity_id=photo.id,
        facility_id=photo.facility_id,
    )
    await session.flush()
    # Delete the file after the row; an orphaned file is harmless, a dangling row is not.
    await storage.delete(photo.storage_key)


# ------------------------------------------------------------------ team


async def team(session: AsyncSession, facility_id: uuid.UUID) -> TeamOut:
    members = (
        await session.execute(
            select(User, FacilityMember.role, FacilityMember.created_at)
            .join(FacilityMember, FacilityMember.user_id == User.id)
            .where(FacilityMember.facility_id == facility_id)
            .order_by(FacilityMember.role, User.full_name)
        )
    ).all()
    invites = (
        await session.scalars(
            select(FacilityInvite)
            .where(
                FacilityInvite.facility_id == facility_id,
                FacilityInvite.accepted_at.is_(None),
                FacilityInvite.revoked_at.is_(None),
            )
            .order_by(FacilityInvite.created_at.desc())
        )
    ).all()
    now = utcnow()
    return TeamOut(
        members=[
            MemberOut(user_id=u.id, full_name=u.full_name, email=u.email, role=role, joined_at=at)
            for u, role, at in members
        ],
        invites=[
            InviteOut(
                id=i.id,
                email=i.email,
                role=i.role,
                created_at=i.created_at,
                expires_at=i.expires_at,
                expired=i.expires_at <= now,
            )
            for i in invites
        ],
    )


async def invite_member(
    session: AsyncSession,
    settings: Settings,
    facility: Facility,
    *,
    email: str,
    role: FacilityRole,
    inviter: User,
) -> FacilityInvite:
    email = email.lower()
    existing = await session.scalar(
        select(FacilityMember.user_id)
        .join(User, User.id == FacilityMember.user_id)
        .where(FacilityMember.facility_id == facility.id, User.email == email)
    )
    if existing is not None:
        raise Conflict("That person is already on this facility's team.", code="already_member")
    # Re-inviting replaces any open invite for the same email.
    await session.execute(
        update(FacilityInvite)
        .where(
            FacilityInvite.facility_id == facility.id,
            FacilityInvite.email == email,
            FacilityInvite.accepted_at.is_(None),
            FacilityInvite.revoked_at.is_(None),
        )
        .values(revoked_at=utcnow())
    )
    raw = new_opaque_token()
    invite = FacilityInvite(
        facility_id=facility.id,
        email=email,
        role=role,
        token_hash=hash_token(raw),
        invited_by=inviter.id,
        expires_at=utcnow() + timedelta(days=settings.facility_invite_ttl_days),
    )
    session.add(invite)
    await session.flush()
    await enqueue_email(
        session,
        to=email,
        template="facility_invite",
        context={
            "inviter": inviter.full_name,
            "facility": facility.name,
            "role": role.value,
            "url": f"{settings.app_base_url}/invites/accept?token={raw}",
            "expires_days": settings.facility_invite_ttl_days,
        },
    )
    await audit(
        session,
        actor_id=inviter.id,
        action="facility.invite_sent",
        entity_type="facility_invite",
        entity_id=invite.id,
        facility_id=facility.id,
        after={"role": role.value},
    )
    return invite


async def revoke_invite(
    session: AsyncSession, facility_id: uuid.UUID, invite_id: uuid.UUID, actor_id: uuid.UUID
) -> None:
    invite = await session.get(FacilityInvite, invite_id, with_for_update=True)
    if invite is None or invite.facility_id != facility_id:
        raise NotFound("Invite not found.")
    if invite.accepted_at is None and invite.revoked_at is None:
        invite.revoked_at = utcnow()
        await audit(
            session,
            actor_id=actor_id,
            action="facility.invite_revoked",
            entity_type="facility_invite",
            entity_id=invite.id,
            facility_id=facility_id,
        )


async def _manager_count(session: AsyncSession, facility_id: uuid.UUID) -> int:
    return (
        await session.scalar(
            select(func.count()).where(
                FacilityMember.facility_id == facility_id,
                FacilityMember.role == FacilityRole.MANAGER,
            )
        )
        or 0
    )


async def remove_member(
    session: AsyncSession, facility_id: uuid.UUID, user_id: uuid.UUID, actor_id: uuid.UUID
) -> None:
    # Lock the facility row so two managers can't remove each other at the same time.
    await get_facility(session, facility_id, lock=True)
    member = await session.get(FacilityMember, (facility_id, user_id), with_for_update=True)
    if member is None:
        raise NotFound("Team member not found.")
    if member.role == FacilityRole.MANAGER and await _manager_count(session, facility_id) <= 1:
        raise Conflict(
            "A facility needs at least one manager. Invite another manager first.",
            code="last_manager",
        )
    await session.delete(member)
    await audit(
        session,
        actor_id=actor_id,
        action="facility.member_removed",
        entity_type="user",
        entity_id=user_id,
        facility_id=facility_id,
        before={"role": member.role.value},
    )


async def accept_invite(session: AsyncSession, user: User, raw: str) -> AcceptedInviteOut:
    invite = await session.scalar(
        select(FacilityInvite).where(FacilityInvite.token_hash == hash_token(raw)).with_for_update()
    )
    if (
        invite is None
        or invite.accepted_at is not None
        or invite.revoked_at is not None
        or invite.expires_at <= utcnow()
    ):
        raise BadRequest(
            "This invite is invalid or has expired. Ask the facility manager for a new one.",
            code="invalid_invite",
        )
    if invite.email.lower() != user.email.lower():
        raise Forbidden(
            "This invite was sent to a different email address. Sign in with that address "
            "to accept it.",
            code="invite_email_mismatch",
        )
    facility = await get_facility(session, invite.facility_id)
    if await member_role(session, facility.id, user.id) is not None:
        raise Conflict("You're already on this facility's team.", code="already_member")
    session.add(FacilityMember(facility_id=facility.id, user_id=user.id, role=invite.role))
    invite.accepted_at = utcnow()
    invite.accepted_by = user.id
    try:
        await session.flush()
    except IntegrityError as exc:  # pragma: no cover - concurrent double accept
        raise Conflict("You're already on this facility's team.", code="already_member") from exc
    await audit(
        session,
        actor_id=user.id,
        action="facility.member_added",
        entity_type="user",
        entity_id=user.id,
        facility_id=facility.id,
        after={"role": invite.role.value, "invite_id": str(invite.id)},
    )
    return AcceptedInviteOut(facility_id=facility.id, facility_name=facility.name, role=invite.role)
