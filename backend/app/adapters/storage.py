"""File storage behind an interface. Local disk by default; S3-compatible storage can be added
later by implementing `Storage`.

Keys are server-generated (`facilities/<uuid>/<uuid>.webp`), never taken from user input.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Protocol

import anyio

from app.core.config import Settings

KEY_RE = re.compile(r"^[a-z0-9_\-]+(/[a-z0-9_\-]+)*\.(webp|jpg|png)$")


def is_valid_key(key: str) -> bool:
    return bool(KEY_RE.fullmatch(key)) and ".." not in key


class Storage(Protocol):
    async def put(self, key: str, data: bytes, content_type: str) -> None: ...

    async def get(self, key: str) -> bytes | None: ...

    async def delete(self, key: str) -> None: ...


class LocalDiskStorage:
    def __init__(self, root: Path) -> None:
        self._root = root.resolve()

    def _path(self, key: str) -> Path:
        if not is_valid_key(key):
            raise ValueError("invalid storage key")
        path = (self._root / key).resolve()
        if not path.is_relative_to(self._root):  # defence in depth against traversal
            raise ValueError("invalid storage key")
        return path

    async def put(self, key: str, data: bytes, content_type: str) -> None:
        path = anyio.Path(self._path(key))
        await path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(path.suffix + ".tmp")
        await tmp.write_bytes(data)
        await tmp.rename(path)

    async def get(self, key: str) -> bytes | None:
        path = anyio.Path(self._path(key))
        if not await path.is_file():
            return None
        return await path.read_bytes()

    async def delete(self, key: str) -> None:
        path = anyio.Path(self._path(key))
        await path.unlink(missing_ok=True)


class MemoryStorage:
    """In-memory storage for tests."""

    def __init__(self) -> None:
        self.files: dict[str, tuple[bytes, str]] = {}

    async def put(self, key: str, data: bytes, content_type: str) -> None:
        self.files[key] = (data, content_type)

    async def get(self, key: str) -> bytes | None:
        item = self.files.get(key)
        return item[0] if item else None

    async def delete(self, key: str) -> None:
        self.files.pop(key, None)


def build_storage(settings: Settings) -> Storage:
    return LocalDiskStorage(settings.storage_path)
