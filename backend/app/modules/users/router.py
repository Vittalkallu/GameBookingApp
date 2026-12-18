from __future__ import annotations

import json

from fastapi import APIRouter, Depends, Request, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.core.db import get_session
from app.core.deps import Principal, require_user
from app.core.errors import Conflict
from app.core.ratelimit import Limit, client_ip, enforce
from app.modules.auth.cookies import clear_session_cookies
from app.modules.legal import service as legal
from app.modules.legal.schemas import AcceptLegalIn
from app.modules.users import service
from app.modules.users.schemas import DeleteAccountIn, MeOut, MeUpdateIn, ProfileIn

router = APIRouter(prefix="/me", tags=["me"])

EXPORT_LIMIT = Limit("export", 5, 3600)
DELETE_LIMIT = Limit("delete_account", 5, 3600)


@router.get("", response_model=MeOut)
async def get_me(
    principal: Principal = Depends(require_user), session: AsyncSession = Depends(get_session)
) -> MeOut:
    return await service.me_out(session, principal.user)


@router.patch("", response_model=MeOut)
async def update_me(
    data: MeUpdateIn,
    principal: Principal = Depends(require_user),
    session: AsyncSession = Depends(get_session),
) -> MeOut:
    if data.full_name is not None:
        principal.user.full_name = data.full_name
    if data.date_of_birth is not None:
        if principal.user.date_of_birth is not None:
            raise Conflict(
                "Date of birth can't be changed. Contact support if it's wrong.",
                code="dob_locked",
            )
        principal.user.date_of_birth = data.date_of_birth
    await session.commit()
    return await service.me_out(session, principal.user)


@router.put("/profile", response_model=MeOut)
async def put_profile(
    data: ProfileIn,
    principal: Principal = Depends(require_user),
    session: AsyncSession = Depends(get_session),
) -> MeOut:
    await service.upsert_profile(session, principal.user, data)
    await session.commit()
    return await service.me_out(session, principal.user)


@router.post("/legal-acceptances", response_model=MeOut)
async def accept_legal(
    data: AcceptLegalIn,
    request: Request,
    principal: Principal = Depends(require_user),
    session: AsyncSession = Depends(get_session),
) -> MeOut:
    await legal.accept(
        session, user_id=principal.id, kind=data.kind, version=data.version, ip=client_ip(request)
    )
    await session.commit()
    return await service.me_out(session, principal.user)


@router.get("/export", response_class=Response)
async def export_me(
    principal: Principal = Depends(require_user), session: AsyncSession = Depends(get_session)
) -> Response:
    """Download everything we hold about you as JSON."""
    enforce(EXPORT_LIMIT, str(principal.id))
    data = await service.export_data(session, principal.user)
    return Response(
        json.dumps(data, indent=2),
        media_type="application/json",
        headers={"Content-Disposition": 'attachment; filename="courtbook-data-export.json"'},
    )


@router.delete("", status_code=status.HTTP_204_NO_CONTENT)
async def delete_me(
    data: DeleteAccountIn,
    principal: Principal = Depends(require_user),
    session: AsyncSession = Depends(get_session),
    settings: Settings = Depends(get_settings),
) -> Response:
    enforce(DELETE_LIMIT, str(principal.id))
    await service.delete_account(session, principal.user, password=data.password)
    await session.commit()
    response = Response(status_code=status.HTTP_204_NO_CONTENT)
    clear_session_cookies(response, settings)
    return response
