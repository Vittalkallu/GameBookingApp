"""Cancellation policy: pure logic, no database access.

A facility's policy is a list of tiers, e.g. [{"min_hours_before": 24, "refund_percent": 100},
{"min_hours_before": 2, "refund_percent": 50}]: cancelling at least 24 h before the start gets
100 % back, at least 2 h before gets 50 %, later gets nothing. An empty list means no refunds.
Facility-initiated cancellations always refund in full, whatever the policy says.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime
from itertools import pairwise
from typing import TypedDict

MAX_TIERS = 5
MAX_HOURS = 24 * 30
DEFAULT_POLICY: list[dict[str, int]] = [{"min_hours_before": 24, "refund_percent": 100}]


class Tier(TypedDict):
    min_hours_before: int
    refund_percent: int


def normalise(tiers: Sequence[Tier]) -> list[dict[str, int]]:
    """Sort tiers (longest notice first) and check they make sense. Raises ValueError."""
    if len(tiers) > MAX_TIERS:
        raise ValueError(f"Use at most {MAX_TIERS} refund tiers.")
    ordered = sorted(tiers, key=lambda t: t["min_hours_before"], reverse=True)
    seen: set[int] = set()
    for t in ordered:
        hours, pct = t["min_hours_before"], t["refund_percent"]
        if not 0 <= hours <= MAX_HOURS:
            raise ValueError(f"Notice must be between 0 and {MAX_HOURS} hours.")
        if not 0 <= pct <= 100:
            raise ValueError("Refunds must be between 0 and 100 percent.")
        if hours in seen:
            raise ValueError("Each tier needs a different notice period.")
        seen.add(hours)
    for longer, shorter in pairwise(ordered):
        if shorter["refund_percent"] > longer["refund_percent"]:
            raise ValueError("Cancelling later can't earn a bigger refund than cancelling earlier.")
    return [
        {"min_hours_before": t["min_hours_before"], "refund_percent": t["refund_percent"]}
        for t in ordered
    ]


def refund_percent(policy: Sequence[dict[str, int]], *, starts_at: datetime, now: datetime) -> int:
    """Percent refunded if cancelled at `now`. Notice is measured in exact elapsed time."""
    notice_hours = (starts_at - now).total_seconds() / 3600
    if notice_hours <= 0:
        return 0
    for tier in sorted(policy, key=lambda t: t["min_hours_before"], reverse=True):
        if notice_hours >= tier["min_hours_before"]:
            return tier["refund_percent"]
    return 0


def refund_amount(price_minor: int, percent: int) -> int:
    """price x percent / 100, rounded half-up to a whole minor unit (integers only)."""
    return (price_minor * percent + 50) // 100
