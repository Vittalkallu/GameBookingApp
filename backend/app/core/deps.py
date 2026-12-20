"""Authentication and authorization dependencies.

Every role check happens on the server here. Routes declare what they need:
    user: Principal = Depends(require_user)
    owner: Principal = Depends(require_owner)
    member: FacilityAccess = Depends(require_facility_role(FacilityRole.MANAGER))
"""

from __future__ import annotations

import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass

import structlog
from fastapi import Depends, Path, Request
from sqlalchemy import exists, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import get_session
from app.core.errors import Conflict, Forbidden, NotFound, Unauthorized
from app.core.security import decode_jwt
from app.modules.auth.models import RefreshToken
from app.modules.facilities.models import Facility, FacilityMember, FacilityRole, FacilityStatus
from app.modules.users.models import User, UserStatus

ACCESS_COOKIE = "cb_access"


@dataclass(frozen=True)
class Principal:
    user: User
    amr: tuple[str, ...]
    session_id: uuid.UUID

    @property
    def id(self) -> uuid.UUID:
        return self.user.id

    @property
    def mfa_verified(self) -> bool:
        return "mfa" in self.amr


@dataclass(frozen=True)
class FacilityAccess:
    principal: Principal
    facility_id: uuid.UUID
    role: FacilityRole


async def get_optional_principal(
    request: Request, session: AsyncSession = Depends(get_session)
) -> Principal | None:
    token = request.cookies.get(ACCESS_COOKIE)
    if not token:
        return None
    claims = decode_jwt(token, expected_type="access")
    if claims is None:
        return None
    try:
        user_id = uuid.UUID(claims["sub"])
        session_id = uuid.UUID(claims["sid"])
    except (KeyError, ValueError):
        return None
    user = await session.get(User, user_id)
    if user is None or user.status != UserStatus.ACTIVE:
        return None
    # A logged-out (revoked) session invalidates its access tokens immediately.
    session_alive = await session.scalar(
        select(
            exists().where(RefreshToken.family_id == session_id, RefreshToken.revoked_at.is_(None))
        )
    )
    if not session_alive:
        return None
    structlog.contextvars.bind_contextvars(user_id=str(user.id))
    return Principal(user=user, amr=tuple(claims.get("amr", ())), session_id=session_id)


async def require_user(principal: Principal | None = Depends(get_optional_principal)) -> Principal:
    if principal is None:
        raise Unauthorized()
    return principal


def _require_mfa(principal: Principal) -> None:
    if not principal.user.mfa_enabled:
        raise Forbidden("Set up two-step verification to continue.", code="mfa_enrollment_required")
    if not principal.mfa_verified:
        raise Forbidden("Sign in again with two-step verification.", code="mfa_required")


async def require_mfa_user(principal: Principal = Depends(require_user)) -> Principal:
    """Any signed-in user whose session passed two-step verification (e.g. to register a
    facility, which makes them its manager)."""
    _require_mfa(principal)
    return principal


async def require_owner(principal: Principal = Depends(require_user)) -> Principal:
    if not principal.user.is_owner:
        raise Forbidden()
    _require_mfa(principal)
    return principal


def require_facility_role(
    *roles: FacilityRole, writable: bool = False
) -> Callable[..., Awaitable[FacilityAccess]]:
    """Require membership of the facility in the `facility_id` path parameter.

    Managers must have MFA. Non-members get 404 (not 403) so facility IDs can't be probed.
    `writable=True` additionally refuses changes while the platform owner has the facility
    suspended.
    """
    allowed = set(roles) or {FacilityRole.MANAGER, FacilityRole.STAFF}

    async def _dep(
        facility_id: uuid.UUID = Path(...),
        principal: Principal = Depends(require_user),
        session: AsyncSession = Depends(get_session),
    ) -> FacilityAccess:
        row = (
            await session.execute(
                select(FacilityMember.role, Facility.status)
                .join(Facility, Facility.id == FacilityMember.facility_id)
                .where(
                    FacilityMember.facility_id == facility_id,
                    FacilityMember.user_id == principal.id,
                )
            )
        ).first()
        if row is None:
            raise NotFound("Facility not found.")
        role, status = row
        if role not in allowed:
            raise Forbidden()
        if role == FacilityRole.MANAGER:
            _require_mfa(principal)
        if writable and status == FacilityStatus.SUSPENDED:
            raise Conflict(
                "This facility is suspended by CourtBook, so it can't be changed. "
                "Contact support for help.",
                code="facility_suspended",
            )
        return FacilityAccess(principal=principal, facility_id=facility_id, role=role)

    return _dep
