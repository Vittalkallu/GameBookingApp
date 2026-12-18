from __future__ import annotations

import hashlib
import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.clock import utcnow
from app.core.config import get_settings
from app.core.errors import Conflict, NotFound
from app.modules.legal.models import LegalAcceptance, LegalDocument, LegalKind


async def current_document(session: AsyncSession, kind: LegalKind) -> LegalDocument:
    doc = await session.scalar(
        select(LegalDocument)
        .where(LegalDocument.kind == kind, LegalDocument.effective_at <= utcnow())
        .order_by(LegalDocument.effective_at.desc())
        .limit(1)
    )
    if doc is None:
        raise NotFound(f"No current {kind.value} document.")
    return doc


def hash_ip(ip: str) -> str:
    key = get_settings().jwt_secret.get_secret_value()
    return hashlib.sha256(f"{key}:{ip}".encode()).hexdigest()


async def accept(
    session: AsyncSession, *, user_id: uuid.UUID, kind: LegalKind, version: str, ip: str
) -> LegalAcceptance:
    """Record acceptance of the *current* version; stale versions are rejected."""
    doc = await current_document(session, kind)
    if doc.version != version:
        raise Conflict(
            f"The {kind.value} document has been updated. Please review the latest version.",
            code="legal_version_outdated",
            details={"kind": kind.value, "current_version": doc.version},
        )
    existing = await session.scalar(
        select(LegalAcceptance).where(
            LegalAcceptance.user_id == user_id, LegalAcceptance.document_id == doc.id
        )
    )
    if existing:
        return existing
    acc = LegalAcceptance(user_id=user_id, document_id=doc.id, ip_hash=hash_ip(ip))
    session.add(acc)
    return acc


async def pending_kinds(
    session: AsyncSession, user_id: uuid.UUID, kinds: tuple[LegalKind, ...]
) -> list[LegalKind]:
    pending: list[LegalKind] = []
    for kind in kinds:
        doc = await current_document(session, kind)
        accepted = await session.scalar(
            select(LegalAcceptance.id).where(
                LegalAcceptance.user_id == user_id, LegalAcceptance.document_id == doc.id
            )
        )
        if accepted is None:
            pending.append(kind)
    return pending
