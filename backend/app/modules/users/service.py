from __future__ import annotations

from typing import Any

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.clock import utcnow
from app.core.errors import Conflict, Forbidden
from app.core.security import verify_password
from app.modules.audit.service import record as audit
from app.modules.auth.models import EmailToken, MfaRecoveryCode, OAuthIdentity, RefreshToken
from app.modules.bookings import queries as bookings
from app.modules.facilities.models import Facility, FacilityMember, FacilityRole
from app.modules.legal.models import LegalAcceptance, LegalDocument, LegalKind
from app.modules.legal.service import pending_kinds
from app.modules.notifications.service import enqueue_email
from app.modules.users.models import PlatformRole, PlayerProfile, User, UserStatus
from app.modules.users.schemas import FacilityRoleOut, MeOut, ProfileIn, ProfileOut

# Documents every account must accept. The waiver is accepted at first booking (Phase 3).
REQUIRED_LEGAL = (LegalKind.TERMS, LegalKind.PRIVACY)


async def facility_roles(session: AsyncSession, user: User) -> list[FacilityRoleOut]:
    rows = (
        await session.execute(
            select(FacilityMember.facility_id, Facility.name, FacilityMember.role)
            .join(Facility, Facility.id == FacilityMember.facility_id)
            .where(FacilityMember.user_id == user.id)
            .order_by(Facility.name)
        )
    ).all()
    return [FacilityRoleOut(facility_id=r[0], facility_name=r[1], role=r[2]) for r in rows]


def is_privileged(user: User, roles: list[FacilityRoleOut]) -> bool:
    """Owner and facility managers must use MFA."""
    return user.is_owner or any(r.role == FacilityRole.MANAGER for r in roles)


async def me_out(session: AsyncSession, user: User) -> MeOut:
    roles = await facility_roles(session, user)
    profile = await session.get(PlayerProfile, user.id)
    return MeOut(
        id=user.id,
        email=user.email,
        full_name=user.full_name,
        date_of_birth=user.date_of_birth,
        email_verified=user.email_verified_at is not None,
        platform_role=user.platform_role,
        mfa_enabled=user.mfa_enabled,
        mfa_enrollment_required=is_privileged(user, roles) and not user.mfa_enabled,
        has_password=user.password_hash is not None,
        facility_roles=roles,
        profile=ProfileOut.model_validate(profile) if profile else None,
        pending_legal=await pending_kinds(session, user.id, REQUIRED_LEGAL),
        created_at=user.created_at,
    )


async def upsert_profile(session: AsyncSession, user: User, data: ProfileIn) -> PlayerProfile:
    profile = await session.get(PlayerProfile, user.id)
    if profile is None:
        profile = PlayerProfile(user_id=user.id)
        session.add(profile)
    profile.phone = data.phone
    profile.city = data.city
    profile.sports = sorted(set(data.sports))
    profile.skill_level = data.skill_level
    return profile


async def export_data(session: AsyncSession, user: User) -> dict[str, Any]:
    """Everything we hold about the user, as JSON. Extended by later phases (bookings, etc.)."""
    profile = await session.get(PlayerProfile, user.id)
    acceptances = (
        await session.execute(
            select(LegalDocument.kind, LegalDocument.version, LegalAcceptance.accepted_at)
            .join(LegalDocument, LegalDocument.id == LegalAcceptance.document_id)
            .where(LegalAcceptance.user_id == user.id)
        )
    ).all()
    return {
        "exported_at": utcnow().isoformat(),
        "account": {
            "id": str(user.id),
            "email": user.email,
            "full_name": user.full_name,
            "date_of_birth": user.date_of_birth.isoformat() if user.date_of_birth else None,
            "email_verified_at": _iso(user.email_verified_at),
            "created_at": _iso(user.created_at),
            "last_login_at": _iso(user.last_login_at),
            "mfa_enabled": user.mfa_enabled,
            "platform_role": user.platform_role.value if user.platform_role else None,
        },
        "profile": (
            {
                "phone": profile.phone,
                "city": profile.city,
                "sports": profile.sports,
                "skill_level": profile.skill_level.value if profile.skill_level else None,
            }
            if profile
            else None
        ),
        "legal_acceptances": [
            {"kind": k.value, "version": v, "accepted_at": _iso(at)} for k, v, at in acceptances
        ],
        "facility_roles": [r.model_dump(mode="json") for r in await facility_roles(session, user)],
        "bookings": await bookings.export_for_user(session, user.id),
    }


def _iso(v: Any) -> str | None:
    return v.isoformat() if v else None


async def delete_account(session: AsyncSession, user: User, *, password: str | None) -> None:
    """Anonymise the account. Rows other records depend on (payments, audit) keep the user id
    but lose all personal data."""
    if user.password_hash is not None and not verify_password(user.password_hash, password or ""):
        raise Forbidden("Your password is incorrect.", code="invalid_password")

    if user.platform_role == PlatformRole.OWNER:
        owners = await session.scalar(
            select(func.count()).where(
                User.platform_role == PlatformRole.OWNER, User.status == UserStatus.ACTIVE
            )
        )
        if (owners or 0) <= 1:
            raise Conflict("The last platform owner cannot be deleted.", code="last_owner")

    # A facility must not be left without a manager.
    managed = (
        await session.scalars(
            select(FacilityMember.facility_id).where(
                FacilityMember.user_id == user.id, FacilityMember.role == FacilityRole.MANAGER
            )
        )
    ).all()
    for facility_id in managed:
        count = await session.scalar(
            select(func.count()).where(
                FacilityMember.facility_id == facility_id,
                FacilityMember.role == FacilityRole.MANAGER,
            )
        )
        if (count or 0) <= 1:
            raise Conflict(
                "You are the only manager of a facility. Add another manager or close the "
                "facility before deleting your account.",
                code="sole_facility_manager",
            )

    if await bookings.upcoming_confirmed_count(session, user.id):
        raise Conflict(
            "You have upcoming bookings. Cancel them first, then delete your account.",
            code="upcoming_bookings",
        )
    await bookings.release_user_holds(session, user.id)

    await enqueue_email(
        session, to=user.email, template="account_deleted", context={"name": user.full_name}
    )

    now = utcnow()
    await session.execute(
        update(RefreshToken)
        .where(RefreshToken.user_id == user.id, RefreshToken.revoked_at.is_(None))
        .values(revoked_at=now)
    )
    for model in (EmailToken, MfaRecoveryCode, OAuthIdentity, PlayerProfile, FacilityMember):
        await session.execute(model.__table__.delete().where(model.user_id == user.id))  # type: ignore[attr-defined]

    user.email = f"deleted+{user.id}@deleted.invalid"
    user.full_name = "Deleted user"
    user.password_hash = None
    user.date_of_birth = None
    user.mfa_secret_enc = None
    user.mfa_pending_secret_enc = None
    user.mfa_enabled_at = None
    user.platform_role = None
    user.status = UserStatus.DELETED
    user.deleted_at = now
    await audit(
        session, actor_id=user.id, action="user.deleted", entity_type="user", entity_id=user.id
    )


async def active_owner_emails(session: AsyncSession) -> list[str]:
    """Where to send platform-owner notifications (e.g. a facility awaiting review)."""
    rows = await session.scalars(
        select(User.email).where(
            User.platform_role == PlatformRole.OWNER, User.status == UserStatus.ACTIVE
        )
    )
    return list(rows.all())
