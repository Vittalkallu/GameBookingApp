"""Import every model so Alembic autogenerate and the mapper registry see them all."""

from app.modules.audit.models import AuditLog
from app.modules.auth.models import EmailToken, MfaRecoveryCode, OAuthIdentity, RefreshToken
from app.modules.facilities.models import Facility, FacilityMember
from app.modules.legal.models import LegalAcceptance, LegalDocument
from app.modules.notifications.models import NotificationOutbox
from app.modules.users.models import PlayerProfile, User

__all__ = [
    "AuditLog",
    "EmailToken",
    "Facility",
    "FacilityMember",
    "LegalAcceptance",
    "LegalDocument",
    "MfaRecoveryCode",
    "NotificationOutbox",
    "OAuthIdentity",
    "PlayerProfile",
    "RefreshToken",
    "User",
]
