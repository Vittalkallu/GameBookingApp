"""Price rules. Every rule is an hourly rate in minor units of the facility currency.

Precedence (see pricing.engine): specific date > time window > weekday/weekend > court base
rate > facility default rate. At equal tier: court-specific beats facility-wide, then higher
priority, then newest.
"""

from __future__ import annotations

import uuid
from datetime import date, datetime
from enum import StrEnum

from sqlalchemy import (
    ARRAY,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Integer,
    SmallInteger,
    String,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base, UUIDPk
from app.modules.users.models import str_enum


class PriceRuleKind(StrEnum):
    DATE = "date"  # a specific local date, optionally only a time window of it
    TIME_WINDOW = "time_window"  # e.g. peak 17:00-21:00, optionally only some weekdays
    DAY_TYPE = "day_type"  # all weekdays or all weekend days


class DayType(StrEnum):
    WEEKDAY = "weekday"  # Monday-Friday
    WEEKEND = "weekend"  # Saturday, Sunday


class PriceRule(UUIDPk, Base):
    __tablename__ = "price_rules"
    __table_args__ = (
        CheckConstraint("rate_minor >= 0", name="rate_nonneg"),
        CheckConstraint("priority BETWEEN 0 AND 100", name="priority"),
        CheckConstraint(
            "(start_minute IS NULL) = (end_minute IS NULL) AND (start_minute IS NULL OR "
            "(start_minute >= 0 AND start_minute < end_minute AND end_minute <= 1440))",
            name="window",
        ),
        CheckConstraint(
            "(kind = 'date' AND on_date IS NOT NULL AND day_type IS NULL AND days_of_week IS NULL)"
            " OR (kind = 'time_window' AND start_minute IS NOT NULL AND on_date IS NULL"
            " AND day_type IS NULL)"
            " OR (kind = 'day_type' AND day_type IS NOT NULL AND on_date IS NULL"
            " AND start_minute IS NULL AND days_of_week IS NULL)",
            name="kind_fields",
        ),
    )

    facility_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("facilities.id", ondelete="CASCADE"), index=True, nullable=False
    )
    # NULL = applies to every court of the facility.
    court_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("courts.id", ondelete="CASCADE"), index=True
    )
    kind: Mapped[PriceRuleKind] = mapped_column(
        str_enum(PriceRuleKind, "price_rule_kind"), nullable=False
    )
    label: Mapped[str] = mapped_column(String(60), nullable=False)
    rate_minor: Mapped[int] = mapped_column(Integer, nullable=False)
    priority: Mapped[int] = mapped_column(SmallInteger, default=0, nullable=False)

    on_date: Mapped[date | None] = mapped_column(Date)
    # 0 = Monday … 6 = Sunday; NULL = every day. Only for time windows.
    days_of_week: Mapped[list[int] | None] = mapped_column(ARRAY(SmallInteger))
    day_type: Mapped[DayType | None] = mapped_column(str_enum(DayType, "day_type"))
    start_minute: Mapped[int | None] = mapped_column(SmallInteger)
    end_minute: Mapped[int | None] = mapped_column(SmallInteger)

    # clock_timestamp(), not now(): "newest wins" must order rules created in one transaction.
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("clock_timestamp()"), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )
