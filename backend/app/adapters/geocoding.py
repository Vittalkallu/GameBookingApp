"""Address → coordinates behind an interface.

Default is `NoGeocoder` (offline; managers can type coordinates). `NominatimGeocoder` uses
OpenStreetMap's Nominatim and is opt-in (GEOCODER=nominatim) because it sends the address to an
external service. Results are cached in the database by the caller (facilities service), and
calls are limited to one per second per process, as Nominatim's usage policy requires.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Protocol

import anyio
import httpx
import structlog

from app.core.config import Settings

log = structlog.get_logger(__name__)


@dataclass(frozen=True)
class GeoPoint:
    latitude: float
    longitude: float


class Geocoder(Protocol):
    name: str

    async def geocode(self, address: str) -> GeoPoint | None: ...


class NoGeocoder:
    name = "none"

    async def geocode(self, address: str) -> GeoPoint | None:
        return None


class NominatimGeocoder:
    name = "nominatim"

    def __init__(self, settings: Settings) -> None:
        self._url = settings.nominatim_url.rstrip("/") + "/search"
        self._user_agent = settings.geocoder_user_agent
        self._lock = anyio.Lock()
        self._last_call = 0.0

    async def geocode(self, address: str) -> GeoPoint | None:
        async with self._lock:
            wait = 1.0 - (time.monotonic() - self._last_call)
            if wait > 0:
                await anyio.sleep(wait)
            self._last_call = time.monotonic()
            try:
                async with httpx.AsyncClient(timeout=5.0) as client:
                    r = await client.get(
                        self._url,
                        params={"q": address, "format": "jsonv2", "limit": 1, "countrycodes": "us"},
                        headers={"User-Agent": self._user_agent},
                    )
                r.raise_for_status()
                results = r.json()
            except (httpx.HTTPError, ValueError) as exc:
                # Never log the address itself: it can identify a person's home business.
                log.warning("geocode_failed", provider=self.name, error_type=type(exc).__name__)
                return None
        if not results:
            return None
        return GeoPoint(latitude=float(results[0]["lat"]), longitude=float(results[0]["lon"]))


class FixedGeocoder:
    """Test double: returns the same point for every address and counts calls."""

    name = "fixed"

    def __init__(self, point: GeoPoint | None) -> None:
        self.point = point
        self.calls = 0

    async def geocode(self, address: str) -> GeoPoint | None:
        self.calls += 1
        return self.point


def build_geocoder(settings: Settings) -> Geocoder:
    if settings.geocoder == "nominatim":
        return NominatimGeocoder(settings)
    return NoGeocoder()
