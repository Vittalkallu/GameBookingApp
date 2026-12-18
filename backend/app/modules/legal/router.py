from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import get_session
from app.modules.legal import service
from app.modules.legal.models import LegalKind
from app.modules.legal.schemas import LegalDocumentOut

router = APIRouter(prefix="/legal", tags=["legal"])


@router.get("", response_model=list[LegalDocumentOut])
async def list_current(session: AsyncSession = Depends(get_session)) -> list[LegalDocumentOut]:
    return [
        LegalDocumentOut.model_validate(await service.current_document(session, k))
        for k in LegalKind
    ]


@router.get("/{kind}", response_model=LegalDocumentOut)
async def get_current(
    kind: LegalKind, session: AsyncSession = Depends(get_session)
) -> LegalDocumentOut:
    return LegalDocumentOut.model_validate(await service.current_document(session, kind))
