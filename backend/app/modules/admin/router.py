"""Platform-owner endpoints. Every route requires owner role + an MFA-verified session."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import get_session
from app.core.deps import Principal, require_owner
from app.core.errors import BadRequest, NotFound
from app.modules.audit.service import record as audit
from app.modules.auth.service import revoke_all_sessions
from app.modules.users.models import User, UserStatus
from app.modules.users.schemas import AdminUserOut, AdminUserPage, SuspendIn

router = APIRouter(prefix="/admin", tags=["admin"], dependencies=[Depends(require_owner)])


def _out(u: User) -> AdminUserOut:
    return AdminUserOut(
        id=u.id,
        email=u.email,
        full_name=u.full_name,
        status=u.status,
        platform_role=u.platform_role,
        email_verified_at=u.email_verified_at,
        mfa_enabled=u.mfa_enabled,
        created_at=u.created_at,
        last_login_at=u.last_login_at,
    )


@router.get("/users", response_model=AdminUserPage)
async def list_users(
    q: str | None = Query(default=None, max_length=100),
    status: UserStatus | None = None,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=25, ge=1, le=100),
    session: AsyncSession = Depends(get_session),
) -> AdminUserPage:
    stmt = select(User)
    if q:
        like = f"%{q.replace('%', r'\%').replace('_', r'\_')}%"
        stmt = stmt.where(or_(User.email.ilike(like), User.full_name.ilike(like)))
    if status:
        stmt = stmt.where(User.status == status)
    total = await session.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    rows = (
        await session.scalars(
            stmt.order_by(User.created_at.desc()).offset((page - 1) * page_size).limit(page_size)
        )
    ).all()
    return AdminUserPage(items=[_out(u) for u in rows], total=total, page=page, page_size=page_size)


async def _get_user(session: AsyncSession, user_id: uuid.UUID) -> User:
    user = await session.get(User, user_id, with_for_update=True)
    if user is None or user.status == UserStatus.DELETED:
        raise NotFound("User not found.")
    return user


@router.post("/users/{user_id}/suspend", response_model=AdminUserOut)
async def suspend_user(
    user_id: uuid.UUID,
    data: SuspendIn,
    owner: Principal = Depends(require_owner),
    session: AsyncSession = Depends(get_session),
) -> AdminUserOut:
    if user_id == owner.id:
        raise BadRequest("You can't suspend your own account.", code="cannot_suspend_self")
    user = await _get_user(session, user_id)
    before = {"status": user.status.value}
    user.status = UserStatus.SUSPENDED
    user.suspended_reason = data.reason
    await revoke_all_sessions(session, user.id)
    await audit(
        session,
        actor_id=owner.id,
        action="user.suspended",
        entity_type="user",
        entity_id=user.id,
        before=before,
        after={"status": user.status.value, "reason": data.reason},
    )
    await session.commit()
    return _out(user)


@router.post("/users/{user_id}/reactivate", response_model=AdminUserOut)
async def reactivate_user(
    user_id: uuid.UUID,
    owner: Principal = Depends(require_owner),
    session: AsyncSession = Depends(get_session),
) -> AdminUserOut:
    user = await _get_user(session, user_id)
    before = {"status": user.status.value}
    user.status = UserStatus.ACTIVE
    user.suspended_reason = None
    await audit(
        session,
        actor_id=owner.id,
        action="user.reactivated",
        entity_type="user",
        entity_id=user.id,
        before=before,
        after={"status": user.status.value},
    )
    await session.commit()
    return _out(user)
