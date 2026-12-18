"""Time-zone helpers. Facilities have an IANA zone; we store UTC and convert at the edges.

Wall-clock rules (opening hours, price windows) are evaluated in the facility's zone, so they
follow daylight-saving changes automatically.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, time, timedelta
from functools import lru_cache
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError, available_timezones

MINUTES_PER_DAY = 1440

# Zones offered in the UI for v1 (United States). The API accepts any valid IANA zone.
US_TIMEZONES = (
    "America/New_York",
    "America/Detroit",
    "America/Indiana/Indianapolis",
    "America/Chicago",
    "America/Denver",
    "America/Phoenix",
    "America/Boise",
    "America/Los_Angeles",
    "America/Anchorage",
    "Pacific/Honolulu",
)


@lru_cache(maxsize=1)
def _known_zones() -> frozenset[str]:
    return frozenset(available_timezones())


def is_valid_timezone(name: str) -> bool:
    return name in _known_zones()


@lru_cache(maxsize=256)
def zone(name: str) -> ZoneInfo:
    try:
        return ZoneInfo(name)
    except ZoneInfoNotFoundError as exc:  # pragma: no cover - validated on input
        raise ValueError(f"Unknown time zone: {name}") from exc


def local_to_utc(day: date, minute: int, tz: str) -> datetime:
    """UTC instant of minute-of-day `minute` (0..1440) on local `day` in zone `tz`.

    1440 means the next local midnight. A wall time that doesn't exist (spring-forward gap)
    maps to the instant that wall time would have had before the change, i.e. it is shifted
    forward by the gap; an ambiguous one (fall-back) maps to its first occurrence.
    """
    if minute >= MINUTES_PER_DAY:
        return datetime.combine(day + timedelta(days=1), time(0), tzinfo=zone(tz)).astimezone(UTC)
    wall = datetime.combine(day, time(minute // 60, minute % 60), tzinfo=zone(tz))
    return wall.astimezone(UTC)


def naive_local_to_utc(value: datetime, tz: str) -> datetime:
    """Interpret a naive local datetime in zone `tz`. Aware datetimes are just converted."""
    if value.tzinfo is not None:
        return value.astimezone(UTC)
    return value.replace(tzinfo=zone(tz)).astimezone(UTC)


def wall_time_exists(value: datetime, tz: str) -> bool:
    """False for naive local times inside a spring-forward gap (e.g. 02:30 on DST start)."""
    aware = value.replace(tzinfo=zone(tz))
    return aware.astimezone(UTC).astimezone(zone(tz)).replace(tzinfo=None) == value


def to_local(value: datetime, tz: str) -> datetime:
    return value.astimezone(zone(tz))


def minute_of_day(value: datetime) -> int:
    return value.hour * 60 + value.minute


def format_minute(minute: int) -> str:
    """690 -> '11:30', 1440 -> '24:00'."""
    return f"{minute // 60:02d}:{minute % 60:02d}"
