"""Facility onboarding and team management (facility managers), plus public media."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, File, Form, Request, Response, UploadFile, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.adapters.geocoding import Geocoder
from app.adapters.storage import Storage, is_valid_key
from app.core.config import Settings, get_settings
from app.core.db import get_session
from app.core.deps import (
    FacilityAccess,
    Principal,
    require_facility_role,
    require_mfa_user,
    require_user,
)
from app.core.errors import AppError, NotFound
from app.core.ratelimit import Limit, enforce
from app.modules.courts.service import court_counts
from app.modules.facilities import lifecycle, service
from app.modules.facilities.models import FacilityRole
from app.modules.facilities.schemas import (
    AcceptedInviteOut,
    AcceptInviteIn,
    FacilityCreateIn,
    FacilityOut,
    FacilitySummary,
    FacilityUpdateIn,
    InviteIn,
    InviteOut,
    PhotoOut,
    PhotoUpdateIn,
    TeamOut,
)

router = APIRouter(prefix="/facilities", tags=["facilities"])
invites_router = APIRouter(prefix="/facility-invites", tags=["facilities"])
media_router = APIRouter(prefix="/media", tags=["media"])

CREATE_LIMIT = Limit("facility_create", 10, 3600)
UPLOAD_LIMIT = Limit("photo_upload", 60, 3600)
INVITE_LIMIT = Limit("facility_invite", 30, 3600)

member = require_facility_role()
manager = require_facility_role(FacilityRole.MANAGER)
manager_write = require_facility_role(FacilityRole.MANAGER, writable=True)


class FileTooLarge(AppError):
    status_code = status.HTTP_413_CONTENT_TOO_LARGE
    code = "file_too_large"


def get_storage(request: Request) -> Storage:
    storage: Storage = request.app.state.storage
    return storage


def get_geocoder(request: Request) -> Geocoder:
    geocoder: Geocoder = request.app.state.geocoder
    return geocoder


async def _out(
    session: AsyncSession, settings: Settings, facility_id: uuid.UUID, viewer: uuid.UUID
) -> FacilityOut:
    facility = await service.get_facility(session, facility_id)
    return await lifecycle.facility_out(session, settings, facility, viewer_id=viewer)


# ------------------------------------------------------------------ facilities


@router.get("/mine", response_model=list[FacilitySummary])
async def my_facilities(
    principal: Principal = Depends(require_user), session: AsyncSession = Depends(get_session)
) -> list[FacilitySummary]:
    """Facilities you manage or work at."""
    rows = await service.my_facilities(session, principal.id)
    counts = await court_counts(session, [f.id for f, _ in rows])
    return [
        FacilitySummary(
            id=f.id,
            name=f.name,
            status=f.status,
            city=f.city,
            state=f.state,
            role=role,
            court_count=counts.get(f.id, 0),
        )
        for f, role in rows
    ]


@router.post("", response_model=FacilityOut, status_code=status.HTTP_201_CREATED)
async def create_facility(
    data: FacilityCreateIn,
    principal: Principal = Depends(require_mfa_user),
    session: AsyncSession = Depends(get_session),
    settings: Settings = Depends(get_settings),
) -> FacilityOut:
    """Register a facility as a draft. You become its manager (two-step verification required)."""
    enforce(CREATE_LIMIT, str(principal.id))
    facility = await service.create_facility(session, principal.user, data)
    await session.commit()
    return await _out(session, settings, facility.id, principal.id)


@router.get("/{facility_id}", response_model=FacilityOut)
async def get_facility(
    access: FacilityAccess = Depends(member),
    session: AsyncSession = Depends(get_session),
    settings: Settings = Depends(get_settings),
) -> FacilityOut:
    return await _out(session, settings, access.facility_id, access.principal.id)


@router.patch("/{facility_id}", response_model=FacilityOut)
async def update_facility(
    data: FacilityUpdateIn,
    access: FacilityAccess = Depends(manager_write),
    session: AsyncSession = Depends(get_session),
    settings: Settings = Depends(get_settings),
    geocoder: Geocoder = Depends(get_geocoder),
) -> FacilityOut:
    """Update details. Changing the street address re-geocodes it unless coordinates are given."""
    facility = await service.get_facility(session, access.facility_id, lock=True)
    await service.update_facility(
        session, facility, data, actor_id=access.principal.id, geocoder=geocoder
    )
    await session.commit()
    return await _out(session, settings, facility.id, access.principal.id)


@router.post("/{facility_id}/submit", response_model=FacilityOut)
async def submit_facility(
    access: FacilityAccess = Depends(manager_write),
    session: AsyncSession = Depends(get_session),
    settings: Settings = Depends(get_settings),
) -> FacilityOut:
    """Send the facility to the platform owner for review (needs a complete setup)."""
    facility = await service.get_facility(session, access.facility_id, lock=True)
    await lifecycle.submit(session, settings, facility, access.principal.id)
    await session.commit()
    return await _out(session, settings, facility.id, access.principal.id)


@router.post("/{facility_id}/withdraw", response_model=FacilityOut)
async def withdraw_facility(
    access: FacilityAccess = Depends(manager_write),
    session: AsyncSession = Depends(get_session),
    settings: Settings = Depends(get_settings),
) -> FacilityOut:
    """Take a pending submission back to draft."""
    facility = await service.get_facility(session, access.facility_id, lock=True)
    await lifecycle.withdraw(session, facility, access.principal.id)
    await session.commit()
    return await _out(session, settings, facility.id, access.principal.id)


# ------------------------------------------------------------------ photos


@router.post("/{facility_id}/photos", response_model=PhotoOut, status_code=status.HTTP_201_CREATED)
async def upload_photo(
    file: UploadFile = File(...),
    caption: str = Form(default="", max_length=200),
    access: FacilityAccess = Depends(manager_write),
    session: AsyncSession = Depends(get_session),
    settings: Settings = Depends(get_settings),
    storage: Storage = Depends(get_storage),
) -> PhotoOut:
    """Upload a JPEG, PNG or WebP photo (max 5 MB). It's re-encoded and metadata is removed."""
    enforce(UPLOAD_LIMIT, str(access.principal.id))
    raw = await file.read(settings.max_upload_bytes + 1)
    if len(raw) > settings.max_upload_bytes:
        mb = settings.max_upload_bytes // (1024 * 1024)
        raise FileTooLarge(f"Photos can be at most {mb} MB.")
    facility = await service.get_facility(session, access.facility_id, lock=True)
    photo = await service.add_photo(
        session, storage, settings, facility, raw, caption.strip(), access.principal.id
    )
    await session.commit()
    return service.photo_out(settings, photo)


@router.patch("/{facility_id}/photos/{photo_id}", response_model=PhotoOut)
async def update_photo(
    photo_id: uuid.UUID,
    data: PhotoUpdateIn,
    access: FacilityAccess = Depends(manager_write),
    session: AsyncSession = Depends(get_session),
    settings: Settings = Depends(get_settings),
) -> PhotoOut:
    photo = await service.get_photo(session, access.facility_id, photo_id)
    photo.caption = data.caption
    await session.commit()
    return service.photo_out(settings, photo)


@router.post("/{facility_id}/photos/{photo_id}/cover", response_model=list[PhotoOut])
async def make_cover_photo(
    photo_id: uuid.UUID,
    access: FacilityAccess = Depends(manager_write),
    session: AsyncSession = Depends(get_session),
    settings: Settings = Depends(get_settings),
) -> list[PhotoOut]:
    """Show this photo first."""
    await service.get_facility(session, access.facility_id, lock=True)
    photo = await service.get_photo(session, access.facility_id, photo_id)
    await service.make_cover(session, photo)
    await session.commit()
    return [
        service.photo_out(settings, p)
        for p in await service.list_photos(session, photo.facility_id)
    ]


@router.delete("/{facility_id}/photos/{photo_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_photo(
    photo_id: uuid.UUID,
    access: FacilityAccess = Depends(manager_write),
    session: AsyncSession = Depends(get_session),
    storage: Storage = Depends(get_storage),
) -> Response:
    photo = await service.get_photo(session, access.facility_id, photo_id)
    await service.delete_photo(session, storage, photo, access.principal.id)
    await session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# ------------------------------------------------------------------ team


@router.get("/{facility_id}/team", response_model=TeamOut)
async def get_team(
    access: FacilityAccess = Depends(manager), session: AsyncSession = Depends(get_session)
) -> TeamOut:
    return await service.team(session, access.facility_id)


@router.post(
    "/{facility_id}/invites", response_model=InviteOut, status_code=status.HTTP_201_CREATED
)
async def invite(
    data: InviteIn,
    access: FacilityAccess = Depends(manager_write),
    session: AsyncSession = Depends(get_session),
    settings: Settings = Depends(get_settings),
) -> InviteOut:
    """Email an invite to join the team as a manager or staff member (valid 7 days)."""
    enforce(INVITE_LIMIT, str(access.facility_id))
    facility = await service.get_facility(session, access.facility_id)
    inv = await service.invite_member(
        session, settings, facility, email=data.email, role=data.role, inviter=access.principal.user
    )
    await session.commit()
    return InviteOut(
        id=inv.id,
        email=inv.email,
        role=inv.role,
        created_at=inv.created_at,
        expires_at=inv.expires_at,
        expired=False,
    )


@router.delete("/{facility_id}/invites/{invite_id}", status_code=status.HTTP_204_NO_CONTENT)
async def revoke_invite(
    invite_id: uuid.UUID,
    access: FacilityAccess = Depends(manager),
    session: AsyncSession = Depends(get_session),
) -> Response:
    await service.revoke_invite(session, access.facility_id, invite_id, access.principal.id)
    await session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.delete("/{facility_id}/members/{user_id}", status_code=status.HTTP_204_NO_CONTENT)
async def remove_member(
    user_id: uuid.UUID,
    access: FacilityAccess = Depends(manager),
    session: AsyncSession = Depends(get_session),
) -> Response:
    """Remove someone from the team (yourself included), unless they're the last manager."""
    await service.remove_member(session, access.facility_id, user_id, access.principal.id)
    await session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@invites_router.post("/accept", response_model=AcceptedInviteOut)
async def accept_invite(
    data: AcceptInviteIn,
    principal: Principal = Depends(require_user),
    session: AsyncSession = Depends(get_session),
) -> AcceptedInviteOut:
    """Join a facility's team. The invite must have been sent to your account's email."""
    result = await service.accept_invite(session, principal.user, data.token)
    await session.commit()
    return result


# ------------------------------------------------------------------ media


MEDIA_TYPES = {"webp": "image/webp", "jpg": "image/jpeg", "png": "image/png"}


@media_router.get("/{key:path}", response_class=Response)
async def get_media(key: str, storage: Storage = Depends(get_storage)) -> Response:
    """Serve an uploaded file. Keys are random and server-generated."""
    if not is_valid_key(key):
        raise NotFound()
    data = await storage.get(key)
    if data is None:
        raise NotFound()
    return Response(
        data,
        media_type=MEDIA_TYPES[key.rsplit(".", 1)[1]],
        headers={
            "Cache-Control": "public, max-age=31536000, immutable",
            "Content-Security-Policy": "default-src 'none'; sandbox",
        },
    )
