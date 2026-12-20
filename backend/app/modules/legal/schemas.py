from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field

from app.modules.legal.models import LegalKind


class LegalDocumentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    kind: LegalKind
    version: str
    title: str
    body_md: str
    effective_at: datetime


class AcceptLegalIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: LegalKind
    version: str = Field(max_length=32)
