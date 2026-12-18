"""Idempotent demo data for local development: `make seed`.

Refuses to run unless APP_ENV=dev. Later phases add facilities, courts and bookings here.
All demo accounts share DEMO_PASSWORD (default below). Demo emails use example.com
(reserved for documentation); in dev, Mailpit catches anything sent to them.
"""

from __future__ import annotations

import asyncio
import os
import sys
from datetime import date

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.clock import utcnow
from app.core.config import get_settings
from app.core.db import dispose_engine, get_sessionmaker
from app.core.security import hash_password
from app.modules.legal.models import LegalAcceptance, LegalDocument
from app.modules.users.models import PlatformRole, PlayerProfile, SkillLevel, User

DEFAULT_DEMO_PASSWORD = "courtbook-demo-pass"  # noqa: S105  (dev-only demo credential)

DEMO_USERS = [
    # email, name, owner?, profile
    ("owner@example.com", "Olivia Owner", True, None),
    (
        "player@example.com",
        "Pat Player",
        False,
        ("Austin", ["pickleball", "badminton"], SkillLevel.INTERMEDIATE),
    ),
    ("manager@example.com", "Morgan Manager", False, None),
    ("staff@example.com", "Sam Staff", False, None),
]


async def _ensure_user(
    session: AsyncSession, email: str, name: str, owner: bool, password: str
) -> tuple[User, bool]:
    user = await session.scalar(select(User).where(User.email == email))
    if user is not None:
        return user, False
    user = User(
        email=email,
        full_name=name,
        password_hash=hash_password(password),
        date_of_birth=date(1990, 6, 15),
        email_verified_at=utcnow(),
        password_changed_at=utcnow(),
        platform_role=PlatformRole.OWNER if owner else None,
    )
    session.add(user)
    await session.flush()
    for doc in (await session.scalars(select(LegalDocument))).all():
        session.add(LegalAcceptance(user_id=user.id, document_id=doc.id))
    return user, True


async def seed() -> list[str]:
    password = os.environ.get("DEMO_PASSWORD", DEFAULT_DEMO_PASSWORD)
    created: list[str] = []
    async with get_sessionmaker()() as session:
        for email, name, owner, profile in DEMO_USERS:
            user, is_new = await _ensure_user(session, email, name, owner, password)
            if is_new:
                created.append(email)
                if profile:
                    city, sports, level = profile
                    session.add(
                        PlayerProfile(user_id=user.id, city=city, sports=sports, skill_level=level)
                    )
        await session.commit()
    await dispose_engine()
    return created


def main() -> int:
    if get_settings().app_env != "dev":
        sys.stderr.write("Refusing to seed: APP_ENV is not 'dev'.\n")
        return 1
    created = asyncio.run(seed())
    sys.stdout.write(
        ("Created: " + ", ".join(created) if created else "Demo data already present.") + "\n"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
