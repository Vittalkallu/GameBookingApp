"""Import every model so Alembic autogenerate and the mapper registry see them all."""

from app.modules.audit.models import AuditLog
from app.modules.auth.models import EmailToken, MfaRecoveryCode, OAuthIdentity, RefreshToken
from app.modules.bookings.models import Booking
from app.modules.courts.models import Closure, Court, MaintenanceBlock, OpeningHours
from app.modules.facilities.models import (
    Facility,
    FacilityInvite,
    FacilityMember,
    FacilityPhoto,
    GeocodeCache,
)
from app.modules.legal.models import LegalAcceptance, LegalDocument
from app.modules.notifications.models import NotificationOutbox
from app.modules.pricing.models import PriceRule
from app.modules.users.models import PlayerProfile, User

__all__ = [
    "AuditLog",
    "Booking",
    "Closure",
    "Court",
    "EmailToken",
    "Facility",
    "FacilityInvite",
    "FacilityMember",
    "FacilityPhoto",
    "GeocodeCache",
    "LegalAcceptance",
    "LegalDocument",
    "MaintenanceBlock",
    "MfaRecoveryCode",
    "NotificationOutbox",
    "OAuthIdentity",
    "OpeningHours",
    "PlayerProfile",
    "PriceRule",
    "RefreshToken",
    "User",
]
