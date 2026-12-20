"""Authentication business logic: signup, verification, login + lockout, sessions, MFA."""

from __future__ import annotations

import base64
import io
import secrets
import uuid
from dataclasses import dataclass
from datetime import timedelta

import pyotp
import qrcode
import qrcode.image.svg
import structlog
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.clock import utcnow
from app.core.config import Settings
from app.core.errors import AppError, BadRequest, Conflict, Forbidden, TooManyRequests, Unauthorized
from app.core.security import (
    constant_time_equals,
    decrypt_secret,
    encode_jwt,
    encrypt_secret,
    hash_password,
    hash_token,
    new_opaque_token,
    password_needs_rehash,
    verify_password,
)
from app.modules.audit.service import record as audit
from app.modules.auth.models import EmailToken, EmailTokenPurpose, MfaRecoveryCode, RefreshToken
from app.modules.auth.schemas import SignupIn
from app.modules.legal import service as legal
from app.modules.legal.models import LegalKind
from app.modules.notifications.service import enqueue_email
from app.modules.users.models import User, UserStatus

log = structlog.get_logger(__name__)

MFA_ISSUER = "CourtBook"
RECOVERY_CODE_COUNT = 10


class EmailNotVerified(AppError):
    status_code = 403
    code = "email_not_verified"
    message = "Please confirm your email address first. Check your inbox for the link."


class AccountLocked(TooManyRequests):
    code = "account_locked"


class RefreshSuperseded(AppError):
    """Another tab rotated this refresh token moments ago; the client should just retry."""

    status_code = 409
    code = "refresh_superseded"
    message = "Session was refreshed elsewhere. Retry the request."


INVALID_CREDENTIALS = "Email or password is incorrect."


# ----------------------------------------------------------------- email tokens


async def _issue_email_token(
    session: AsyncSession, user: User, purpose: EmailTokenPurpose, ttl: timedelta
) -> str:
    # Invalidate earlier unused tokens of the same purpose: only the newest link works.
    await session.execute(
        update(EmailToken)
        .where(
            EmailToken.user_id == user.id,
            EmailToken.purpose == purpose,
            EmailToken.used_at.is_(None),
        )
        .values(used_at=utcnow())
    )
    raw = new_opaque_token()
    session.add(
        EmailToken(
            user_id=user.id,
            purpose=purpose,
            token_hash=hash_token(raw),
            expires_at=utcnow() + ttl,
        )
    )
    return raw


async def _consume_email_token(session: AsyncSession, raw: str, purpose: EmailTokenPurpose) -> User:
    token = await session.scalar(
        select(EmailToken)
        .where(EmailToken.token_hash == hash_token(raw), EmailToken.purpose == purpose)
        .with_for_update()
    )
    if token is None or token.used_at is not None or token.expires_at <= utcnow():
        raise BadRequest("This link is invalid or has expired.", code="invalid_token")
    user = await session.get(User, token.user_id)
    if user is None or user.status == UserStatus.DELETED:
        raise BadRequest("This link is invalid or has expired.", code="invalid_token")
    token.used_at = utcnow()
    return user


async def send_verification(session: AsyncSession, settings: Settings, user: User) -> None:
    raw = await _issue_email_token(
        session,
        user,
        EmailTokenPurpose.VERIFY_EMAIL,
        timedelta(hours=settings.email_verify_ttl_hours),
    )
    await enqueue_email(
        session,
        to=user.email,
        template="verify_email",
        context={
            "name": user.full_name,
            "url": f"{settings.app_base_url}/verify-email?token={raw}",
            "expires_hours": settings.email_verify_ttl_hours,
        },
    )


# ----------------------------------------------------------------- signup / verify


async def signup(session: AsyncSession, settings: Settings, data: SignupIn, ip: str) -> None:
    """Create an unverified account. Never reveals whether the email is already registered."""
    # Validate legal versions before anything else so the UI can refresh stale text.
    terms = await legal.current_document(session, LegalKind.TERMS)
    privacy = await legal.current_document(session, LegalKind.PRIVACY)
    for doc, given in ((terms, data.accept_terms_version), (privacy, data.accept_privacy_version)):
        if doc.version != given:
            raise Conflict(
                f"The {doc.kind.value} document has been updated. Please review it again.",
                code="legal_version_outdated",
                details={"kind": doc.kind.value, "current_version": doc.version},
            )

    existing = await session.scalar(select(User).where(User.email == data.email))
    if existing is not None:
        if existing.status == UserStatus.ACTIVE:
            await enqueue_email(
                session,
                to=existing.email,
                template="account_exists",
                context={
                    "name": existing.full_name,
                    "login_url": f"{settings.app_base_url}/login",
                    "reset_url": f"{settings.app_base_url}/forgot-password",
                },
            )
        # Equalise timing with the new-account path.
        hash_password(data.password)
        return

    user = User(
        email=data.email,
        full_name=data.full_name,
        password_hash=hash_password(data.password),
        date_of_birth=data.date_of_birth,
        password_changed_at=utcnow(),
    )
    session.add(user)
    await session.flush()
    for kind, version in (
        (LegalKind.TERMS, data.accept_terms_version),
        (LegalKind.PRIVACY, data.accept_privacy_version),
    ):
        await legal.accept(session, user_id=user.id, kind=kind, version=version, ip=ip)
    await send_verification(session, settings, user)
    log.info("user_signed_up", user_id=str(user.id))


async def verify_email(session: AsyncSession, raw: str) -> User:
    user = await _consume_email_token(session, raw, EmailTokenPurpose.VERIFY_EMAIL)
    if user.email_verified_at is None:
        user.email_verified_at = utcnow()
    return user


async def resend_verification(session: AsyncSession, settings: Settings, email: str) -> None:
    user = await session.scalar(select(User).where(User.email == email))
    if user and user.status == UserStatus.ACTIVE and user.email_verified_at is None:
        await send_verification(session, settings, user)


# ----------------------------------------------------------------- login


@dataclass
class LoginResult:
    user: User
    mfa_required: bool


async def authenticate(
    session: AsyncSession, settings: Settings, email: str, password: str
) -> LoginResult:
    """Check credentials with per-account lockout.

    Commits failed-attempt counters itself, because the caller raises (and rolls back) after.
    """
    user = await session.scalar(select(User).where(User.email == email).with_for_update())
    now = utcnow()

    if user is not None and user.locked_until is not None and user.locked_until > now:
        raise AccountLocked(
            "Too many failed sign-in attempts. Try again later or reset your password.",
            headers={"Retry-After": str(int((user.locked_until - now).total_seconds()) + 1)},
        )

    ok = verify_password(user.password_hash if user else None, password)
    if user is None or not ok or user.status == UserStatus.DELETED:
        if user is not None and user.status != UserStatus.DELETED:
            user.failed_login_count += 1
            if user.failed_login_count >= settings.login_max_failures:
                user.locked_until = now + timedelta(minutes=settings.login_lockout_minutes)
                user.failed_login_count = 0
                log.warning("account_locked", user_id=str(user.id))
            await session.commit()
        raise Unauthorized(INVALID_CREDENTIALS, code="invalid_credentials")

    if user.status == UserStatus.SUSPENDED:
        raise Forbidden(
            "This account has been suspended. Contact support if you think this is a mistake.",
            code="account_suspended",
        )

    user.failed_login_count = 0
    user.locked_until = None
    if user.password_hash and password_needs_rehash(user.password_hash):
        user.password_hash = hash_password(password)

    if user.email_verified_at is None:
        await session.commit()
        raise EmailNotVerified()

    return LoginResult(user=user, mfa_required=user.mfa_enabled)


def mfa_challenge_token(settings: Settings, user: User) -> str:
    return encode_jwt(
        {"sub": str(user.id), "typ": "mfa"},
        timedelta(seconds=settings.mfa_challenge_ttl_seconds),
    )


# ----------------------------------------------------------------- sessions


@dataclass
class IssuedSession:
    access: str
    refresh: str
    family_id: uuid.UUID


def _access_token(settings: Settings, user: User, family_id: uuid.UUID, amr: list[str]) -> str:
    return encode_jwt(
        {"sub": str(user.id), "typ": "access", "sid": str(family_id), "amr": amr},
        timedelta(seconds=settings.access_token_ttl_seconds),
    )


async def start_session(
    session: AsyncSession, settings: Settings, user: User, amr: list[str]
) -> IssuedSession:
    family_id = uuid.uuid4()
    raw = new_opaque_token()
    session.add(
        RefreshToken(
            user_id=user.id,
            family_id=family_id,
            token_hash=hash_token(raw),
            amr=amr,
            expires_at=utcnow() + timedelta(days=settings.refresh_token_ttl_days),
        )
    )
    user.last_login_at = utcnow()
    return IssuedSession(_access_token(settings, user, family_id, amr), raw, family_id)


async def revoke_family(session: AsyncSession, family_id: uuid.UUID) -> None:
    await session.execute(
        update(RefreshToken)
        .where(RefreshToken.family_id == family_id, RefreshToken.revoked_at.is_(None))
        .values(revoked_at=utcnow())
    )


async def revoke_all_sessions(
    session: AsyncSession, user_id: uuid.UUID, *, except_family: uuid.UUID | None = None
) -> None:
    stmt = update(RefreshToken).where(
        RefreshToken.user_id == user_id, RefreshToken.revoked_at.is_(None)
    )
    if except_family is not None:
        stmt = stmt.where(RefreshToken.family_id != except_family)
    await session.execute(stmt.values(revoked_at=utcnow()))


async def rotate_refresh(session: AsyncSession, settings: Settings, raw: str) -> IssuedSession:
    """Exchange a refresh token for a new pair. Reuse of a rotated token revokes the family."""
    token = await session.scalar(
        select(RefreshToken).where(RefreshToken.token_hash == hash_token(raw)).with_for_update()
    )
    now = utcnow()
    if token is None or token.revoked_at is not None or token.expires_at <= now:
        raise Unauthorized(
            "Your session has expired. Please sign in again.", code="session_expired"
        )

    if token.replaced_at is not None:
        if now - token.replaced_at <= timedelta(seconds=settings.refresh_reuse_grace_seconds):
            raise RefreshSuperseded()
        # A token rotated long ago is being replayed: assume theft, kill the whole login.
        await revoke_family(session, token.family_id)
        await session.commit()
        log.warning("refresh_token_reuse_detected", user_id=str(token.user_id))
        raise Unauthorized(
            "Your session has expired. Please sign in again.", code="session_expired"
        )

    user = await session.get(User, token.user_id)
    if user is None or user.status != UserStatus.ACTIVE:
        raise Unauthorized(
            "Your session has expired. Please sign in again.", code="session_expired"
        )

    token.replaced_at = now
    new_raw = new_opaque_token()
    session.add(
        RefreshToken(
            user_id=user.id,
            family_id=token.family_id,
            token_hash=hash_token(new_raw),
            amr=list(token.amr),
            expires_at=now + timedelta(days=settings.refresh_token_ttl_days),
        )
    )
    return IssuedSession(
        _access_token(settings, user, token.family_id, list(token.amr)), new_raw, token.family_id
    )


async def find_family(session: AsyncSession, raw: str) -> uuid.UUID | None:
    return await session.scalar(
        select(RefreshToken.family_id).where(RefreshToken.token_hash == hash_token(raw))
    )


# ----------------------------------------------------------------- passwords


async def forgot_password(session: AsyncSession, settings: Settings, email: str) -> None:
    user = await session.scalar(select(User).where(User.email == email))
    if user is None or user.status != UserStatus.ACTIVE:
        return
    raw = await _issue_email_token(
        session,
        user,
        EmailTokenPurpose.RESET_PASSWORD,
        timedelta(minutes=settings.password_reset_ttl_minutes),
    )
    await enqueue_email(
        session,
        to=user.email,
        template="reset_password",
        context={
            "name": user.full_name,
            "url": f"{settings.app_base_url}/reset-password?token={raw}",
            "expires_minutes": settings.password_reset_ttl_minutes,
        },
    )


async def _set_password(
    session: AsyncSession,
    settings: Settings,
    user: User,
    new_password: str,
    *,
    keep_family: uuid.UUID | None = None,
) -> None:
    user.password_hash = hash_password(new_password)
    user.password_changed_at = utcnow()
    user.failed_login_count = 0
    user.locked_until = None
    await revoke_all_sessions(session, user.id, except_family=keep_family)
    await enqueue_email(
        session,
        to=user.email,
        template="password_changed",
        context={"name": user.full_name, "reset_url": f"{settings.app_base_url}/forgot-password"},
    )


async def reset_password(
    session: AsyncSession, settings: Settings, raw: str, new_password: str
) -> None:
    user = await _consume_email_token(session, raw, EmailTokenPurpose.RESET_PASSWORD)
    # Clicking an emailed link proves control of the address.
    if user.email_verified_at is None:
        user.email_verified_at = utcnow()
    await _set_password(session, settings, user, new_password)


async def change_password(
    session: AsyncSession,
    settings: Settings,
    user: User,
    current: str,
    new: str,
    family_id: uuid.UUID,
) -> None:
    if user.password_hash is None or not verify_password(user.password_hash, current):
        raise Forbidden("Your current password is incorrect.", code="invalid_password")
    await _set_password(session, settings, user, new, keep_family=family_id)


# ----------------------------------------------------------------- MFA (TOTP)


def _totp(secret: str) -> pyotp.TOTP:
    return pyotp.TOTP(secret)


def _verify_totp(user: User, secret: str, code: str) -> bool:
    """Accept the current 30s step +/-1, and never the same step twice (replay protection)."""
    totp = _totp(secret)
    now = utcnow()
    current_step = int(totp.timecode(now))
    for offset in (0, -1, 1):
        step = current_step + offset
        expected = totp.generate_otp(step)
        if constant_time_equals(expected, code):
            if user.mfa_last_used_step is not None and step <= user.mfa_last_used_step:
                return False
            user.mfa_last_used_step = step
            return True
    return False


def _qr_svg(uri: str) -> str:
    img = qrcode.make(uri, image_factory=qrcode.image.svg.SvgPathImage, box_size=8, border=2)
    buf = io.BytesIO()
    img.save(buf)
    return "data:image/svg+xml;base64," + base64.b64encode(buf.getvalue()).decode()


def begin_mfa_setup(user: User) -> tuple[str, str, str]:
    if user.mfa_enabled:
        raise Conflict("Two-step verification is already on.", code="mfa_already_enabled")
    secret = pyotp.random_base32()
    user.mfa_pending_secret_enc = encrypt_secret(secret)
    uri = _totp(secret).provisioning_uri(name=user.email, issuer_name=MFA_ISSUER)
    return secret, uri, _qr_svg(uri)


def _new_recovery_codes() -> list[str]:
    alphabet = "abcdefghjkmnpqrstuvwxyz23456789"  # no look-alikes
    return [
        "-".join("".join(secrets.choice(alphabet) for _ in range(5)) for _ in range(2))
        for _ in range(RECOVERY_CODE_COUNT)
    ]


def _normalise_recovery(code: str) -> str:
    return code.strip().lower().replace(" ", "")


async def _replace_recovery_codes(session: AsyncSession, user: User) -> list[str]:
    await session.execute(
        MfaRecoveryCode.__table__.delete().where(MfaRecoveryCode.user_id == user.id)  # type: ignore[attr-defined]
    )
    codes = _new_recovery_codes()
    for c in codes:
        session.add(MfaRecoveryCode(user_id=user.id, code_hash=hash_token(_normalise_recovery(c))))
    return codes


async def confirm_mfa_setup(
    session: AsyncSession, settings: Settings, user: User, code: str
) -> list[str]:
    if user.mfa_enabled:
        raise Conflict("Two-step verification is already on.", code="mfa_already_enabled")
    secret = decrypt_secret(user.mfa_pending_secret_enc) if user.mfa_pending_secret_enc else None
    if secret is None:
        raise BadRequest("Start two-step setup first.", code="mfa_setup_not_started")
    if not _verify_totp(user, secret, code):
        raise BadRequest(
            "That code didn't match. Check your authenticator app.", code="invalid_mfa_code"
        )
    user.mfa_secret_enc = encrypt_secret(secret)
    user.mfa_pending_secret_enc = None
    user.mfa_enabled_at = utcnow()
    codes = await _replace_recovery_codes(session, user)
    await enqueue_email(
        session,
        to=user.email,
        template="mfa_changed",
        context={
            "name": user.full_name,
            "enabled": True,
            "reset_url": f"{settings.app_base_url}/forgot-password",
        },
    )
    await audit(
        session, actor_id=user.id, action="mfa.enabled", entity_type="user", entity_id=user.id
    )
    return codes


async def verify_second_factor(
    session: AsyncSession,
    settings: Settings,
    user: User,
    code: str | None,
    recovery_code: str | None,
) -> None:
    """Verify a TOTP or one-time recovery code; failures count towards account lockout."""
    now = utcnow()
    if user.locked_until is not None and user.locked_until > now:
        raise AccountLocked("Too many failed attempts. Try again later.")
    secret = decrypt_secret(user.mfa_secret_enc) if user.mfa_secret_enc else None
    ok = False
    if secret and code:
        ok = _verify_totp(user, secret, code)
    elif recovery_code:
        row = await session.scalar(
            select(MfaRecoveryCode).where(
                MfaRecoveryCode.user_id == user.id,
                MfaRecoveryCode.code_hash == hash_token(_normalise_recovery(recovery_code)),
                MfaRecoveryCode.used_at.is_(None),
            )
        )
        if row is not None:
            row.used_at = now
            ok = True
    if not ok:
        user.failed_login_count += 1
        if user.failed_login_count >= settings.login_max_failures:
            user.locked_until = now + timedelta(minutes=settings.login_lockout_minutes)
            user.failed_login_count = 0
        await session.commit()
        raise BadRequest("That code didn't work. Try again.", code="invalid_mfa_code")
    user.failed_login_count = 0


async def disable_mfa(
    session: AsyncSession, settings: Settings, user: User, password: str, code: str
) -> None:
    if not user.mfa_enabled:
        raise Conflict("Two-step verification is not on.", code="mfa_not_enabled")
    if user.password_hash is None or not verify_password(user.password_hash, password):
        raise Forbidden("Your password is incorrect.", code="invalid_password")
    await verify_second_factor(session, settings, user, code, None)
    user.mfa_secret_enc = None
    user.mfa_enabled_at = None
    user.mfa_last_used_step = None
    await session.execute(
        MfaRecoveryCode.__table__.delete().where(MfaRecoveryCode.user_id == user.id)  # type: ignore[attr-defined]
    )
    await enqueue_email(
        session,
        to=user.email,
        template="mfa_changed",
        context={
            "name": user.full_name,
            "enabled": False,
            "reset_url": f"{settings.app_base_url}/forgot-password",
        },
    )
    await audit(
        session, actor_id=user.id, action="mfa.disabled", entity_type="user", entity_id=user.id
    )


async def regenerate_recovery_codes(session: AsyncSession, user: User) -> list[str]:
    if not user.mfa_enabled:
        raise Conflict("Two-step verification is not on.", code="mfa_not_enabled")
    return await _replace_recovery_codes(session, user)
