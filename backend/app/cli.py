"""Admin command line. Usage: uv run python -m app.cli <command> [options]

Commands:
  create-owner --email EMAIL --name NAME   Create (or promote) a platform owner. Prompts for a
                                           password. The owner must set up MFA at first sign-in.
  export-openapi [--out PATH]              Write the OpenAPI schema as JSON.
"""

from __future__ import annotations

import argparse
import asyncio
import getpass
import json
import os
import sys
from pathlib import Path

from pydantic import TypeAdapter, ValidationError
from sqlalchemy import select


async def create_owner(email: str, name: str, password: str) -> str:
    from app.core.clock import utcnow
    from app.core.db import dispose_engine, get_sessionmaker
    from app.core.security import hash_password
    from app.modules.audit.service import record as audit
    from app.modules.users.models import PlatformRole, User, UserStatus

    async with get_sessionmaker()() as session:
        user = await session.scalar(select(User).where(User.email == email))
        if user is None:
            user = User(
                email=email,
                full_name=name,
                password_hash=hash_password(password),
                email_verified_at=utcnow(),
                password_changed_at=utcnow(),
            )
            session.add(user)
            action = "created"
        else:
            action = "promoted"
        user.platform_role = PlatformRole.OWNER
        user.status = UserStatus.ACTIVE
        await session.flush()
        await audit(
            session, actor_id=None, action=f"owner.{action}", entity_type="user", entity_id=user.id
        )
        await session.commit()
    await dispose_engine()
    return action


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="app.cli")
    sub = parser.add_subparsers(dest="cmd", required=True)
    p_owner = sub.add_parser("create-owner")
    p_owner.add_argument("--email", required=True)
    p_owner.add_argument("--name", required=True)
    p_api = sub.add_parser("export-openapi")
    p_api.add_argument("--out", default="-")
    args = parser.parse_args(argv)

    if args.cmd == "create-owner":
        from pydantic import EmailStr

        try:
            email = TypeAdapter(EmailStr).validate_python(args.email).lower()
        except ValidationError:
            print("Invalid email address.", file=sys.stderr)
            return 2
        # Non-interactive use (scripts/CI): OWNER_PASSWORD env var.
        password = os.environ.get("OWNER_PASSWORD") or getpass.getpass("Password: ")
        if not os.environ.get("OWNER_PASSWORD") and password != getpass.getpass("Repeat: "):
            print("Passwords do not match.", file=sys.stderr)
            return 2
        from app.modules.auth.schemas import Password

        try:
            TypeAdapter(Password).validate_python(password)
        except ValidationError as exc:
            print(exc.errors()[0]["msg"], file=sys.stderr)
            return 2
        action = asyncio.run(create_owner(email, args.name, password))
        print(f"Owner {action}. Sign in and set up two-step verification to use admin pages.")
        return 0

    if args.cmd == "export-openapi":
        os.environ.setdefault("JOBS_ENABLED", "false")
        from app.main import create_app

        app = create_app()
        spec = app.openapi()
        # Clients use the API prefix as their base URL, so publish paths relative to it.
        prefix = app.state.settings.api_prefix
        spec["servers"] = [{"url": prefix}]
        spec["paths"] = {
            (k[len(prefix) :] if k.startswith(prefix) else k): v for k, v in spec["paths"].items()
        }
        schema = json.dumps(spec, indent=2)
        if args.out == "-":
            print(schema)
        else:
            Path(args.out).write_text(schema + "\n")
        return 0
    return 1


if __name__ == "__main__":
    sys.exit(main())
