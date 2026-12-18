#!/usr/bin/env python3
"""Create .env from .env.example with freshly generated secrets.

Refuses to overwrite an existing .env. Standard library only.
"""

from __future__ import annotations

import base64
import secrets
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
EXAMPLE = ROOT / ".env.example"
TARGET = ROOT / ".env"

GENERATORS = {
    "POSTGRES_PASSWORD": lambda: secrets.token_urlsafe(24),
    "JWT_SECRET": lambda: secrets.token_urlsafe(64),
    "MFA_ENCRYPTION_KEY": lambda: base64.urlsafe_b64encode(secrets.token_bytes(32)).decode(),
}


def main() -> int:
    if TARGET.exists():
        print(".env already exists; leaving it untouched.")
        return 0
    lines = []
    for line in EXAMPLE.read_text().splitlines():
        key, sep, _ = line.partition("=")
        if sep and key in GENERATORS:
            line = f"{key}={GENERATORS[key]()}"
        lines.append(line)
    TARGET.write_text("\n".join(lines) + "\n")
    TARGET.chmod(0o600)
    print("Created .env with generated secrets.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
