from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Request, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.core.db import get_session
from app.core.deps import Principal, require_user
from app.core.errors import Unauthorized
from app.core.middleware import CSRF_COOKIE, csrf_token_valid, new_csrf_token, set_csrf_cookie
from app.core.ratelimit import (
    EMAIL_SEND_LIMIT,
    LOGIN_LIMIT,
    MFA_LIMIT,
    SIGNUP_LIMIT,
    TOKEN_LIMIT,
    client_ip,
    rate_limit,
)
from app.core.security import decode_jwt
from app.modules.auth import service
from app.modules.auth.cookies import (
    MFA_COOKIE,
    REFRESH_COOKIE,
    clear_mfa_cookie,
    clear_session_cookies,
    set_mfa_cookie,
    set_session_cookies,
)
from app.modules.auth.schemas import (
    ChangePasswordIn,
    CsrfOut,
    EmailIn,
    LoginIn,
    LoginOut,
    MessageOut,
    MfaChallengeIn,
    MfaCodeIn,
    MfaDisableIn,
    MfaEnabledOut,
    MfaSetupOut,
    ProvidersOut,
    RecoveryCodesOut,
    ResetPasswordIn,
    SignupIn,
    TokenIn,
)
from app.modules.users.models import User, UserStatus
from app.modules.users.schemas import MeOut
from app.modules.users.service import me_out

router = APIRouter(prefix="/auth", tags=["auth"])

CHECK_EMAIL = "If the address can receive email, we've sent a message. Check your inbox."


@router.get("/csrf", response_model=CsrfOut)
async def csrf(
    request: Request, response: Response, settings: Settings = Depends(get_settings)
) -> CsrfOut:
    """Return the CSRF token (and set its cookie if missing). Send it back as X-CSRF-Token."""
    token = request.cookies.get(CSRF_COOKIE)
    if token is None or not csrf_token_valid(settings, token):
        token = new_csrf_token(settings)
    set_csrf_cookie(response, settings, token)
    return CsrfOut(csrf_token=token)


@router.get("/providers", response_model=ProvidersOut)
async def providers(settings: Settings = Depends(get_settings)) -> ProvidersOut:
    return ProvidersOut(google=settings.google_enabled)


@router.post(
    "/signup",
    response_model=MessageOut,
    status_code=status.HTTP_202_ACCEPTED,
    dependencies=[Depends(rate_limit(SIGNUP_LIMIT))],
)
async def signup(
    data: SignupIn,
    request: Request,
    session: AsyncSession = Depends(get_session),
    settings: Settings = Depends(get_settings),
) -> MessageOut:
    await service.signup(session, settings, data, client_ip(request))
    await session.commit()
    return MessageOut(message="Check your email to confirm your account.")


@router.post(
    "/verify-email", response_model=MessageOut, dependencies=[Depends(rate_limit(TOKEN_LIMIT))]
)
async def verify_email(data: TokenIn, session: AsyncSession = Depends(get_session)) -> MessageOut:
    await service.verify_email(session, data.token)
    await session.commit()
    return MessageOut(message="Email confirmed. You can now sign in.")


@router.post(
    "/resend-verification",
    response_model=MessageOut,
    status_code=status.HTTP_202_ACCEPTED,
    dependencies=[Depends(rate_limit(EMAIL_SEND_LIMIT))],
)
async def resend_verification(
    data: EmailIn,
    session: AsyncSession = Depends(get_session),
    settings: Settings = Depends(get_settings),
) -> MessageOut:
    await service.resend_verification(session, settings, data.email)
    await session.commit()
    return MessageOut(message=CHECK_EMAIL)


@router.post("/login", response_model=LoginOut, dependencies=[Depends(rate_limit(LOGIN_LIMIT))])
async def login(
    data: LoginIn,
    response: Response,
    session: AsyncSession = Depends(get_session),
    settings: Settings = Depends(get_settings),
) -> LoginOut:
    result = await service.authenticate(session, settings, data.email, data.password)
    if result.mfa_required:
        await session.commit()
        set_mfa_cookie(response, settings, service.mfa_challenge_token(settings, result.user))
        return LoginOut(status="mfa_required")
    issued = await service.start_session(session, settings, result.user, ["pwd"])
    await session.commit()
    set_session_cookies(response, settings, access=issued.access, refresh=issued.refresh)
    return LoginOut(status="ok", user=await me_out(session, result.user))


@router.post(
    "/mfa/challenge", response_model=LoginOut, dependencies=[Depends(rate_limit(MFA_LIMIT))]
)
async def mfa_challenge(
    data: MfaChallengeIn,
    request: Request,
    response: Response,
    session: AsyncSession = Depends(get_session),
    settings: Settings = Depends(get_settings),
) -> LoginOut:
    """Second step of login for MFA-enabled accounts (uses the cb_mfa cookie from /login)."""
    claims = decode_jwt(request.cookies.get(MFA_COOKIE, ""), expected_type="mfa")
    if claims is None:
        raise Unauthorized("Your sign-in attempt expired. Please start again.", code="mfa_expired")
    user = await session.get(User, uuid.UUID(claims["sub"]), with_for_update=True)
    if user is None or user.status != UserStatus.ACTIVE:
        raise Unauthorized("Your sign-in attempt expired. Please start again.", code="mfa_expired")
    await service.verify_second_factor(session, settings, user, data.code, data.recovery_code)
    issued = await service.start_session(session, settings, user, ["pwd", "mfa"])
    await session.commit()
    clear_mfa_cookie(response, settings)
    set_session_cookies(response, settings, access=issued.access, refresh=issued.refresh)
    return LoginOut(status="ok", user=await me_out(session, user))


@router.post("/refresh", response_model=MessageOut, dependencies=[Depends(rate_limit(TOKEN_LIMIT))])
async def refresh(
    request: Request,
    response: Response,
    session: AsyncSession = Depends(get_session),
    settings: Settings = Depends(get_settings),
) -> MessageOut:
    raw = request.cookies.get(REFRESH_COOKIE)
    if not raw:
        raise Unauthorized(
            "Your session has expired. Please sign in again.", code="session_expired"
        )
    issued = await service.rotate_refresh(session, settings, raw)
    await session.commit()
    set_session_cookies(response, settings, access=issued.access, refresh=issued.refresh)
    return MessageOut(message="Session refreshed.")


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
async def logout(
    request: Request,
    session: AsyncSession = Depends(get_session),
    settings: Settings = Depends(get_settings),
) -> Response:
    raw = request.cookies.get(REFRESH_COOKIE)
    if raw:
        family = await service.find_family(session, raw)
        if family is not None:
            await service.revoke_family(session, family)
            await session.commit()
    response = Response(status_code=status.HTTP_204_NO_CONTENT)
    clear_session_cookies(response, settings)
    return response


@router.post(
    "/forgot-password",
    response_model=MessageOut,
    status_code=status.HTTP_202_ACCEPTED,
    dependencies=[Depends(rate_limit(EMAIL_SEND_LIMIT))],
)
async def forgot_password(
    data: EmailIn,
    session: AsyncSession = Depends(get_session),
    settings: Settings = Depends(get_settings),
) -> MessageOut:
    await service.forgot_password(session, settings, data.email)
    await session.commit()
    return MessageOut(message=CHECK_EMAIL)


@router.post(
    "/reset-password", response_model=MessageOut, dependencies=[Depends(rate_limit(TOKEN_LIMIT))]
)
async def reset_password(
    data: ResetPasswordIn,
    response: Response,
    session: AsyncSession = Depends(get_session),
    settings: Settings = Depends(get_settings),
) -> MessageOut:
    await service.reset_password(session, settings, data.token, data.new_password)
    await session.commit()
    clear_session_cookies(response, settings)
    return MessageOut(message="Password updated. Sign in with your new password.")


@router.post(
    "/change-password", response_model=MessageOut, dependencies=[Depends(rate_limit(LOGIN_LIMIT))]
)
async def change_password(
    data: ChangePasswordIn,
    principal: Principal = Depends(require_user),
    session: AsyncSession = Depends(get_session),
    settings: Settings = Depends(get_settings),
) -> MessageOut:
    await service.change_password(
        session,
        settings,
        principal.user,
        data.current_password,
        data.new_password,
        principal.session_id,
    )
    await session.commit()
    return MessageOut(message="Password changed. Other devices have been signed out.")


# ---------------------------------------------------------------- MFA management


@router.post("/mfa/setup", response_model=MfaSetupOut)
async def mfa_setup(
    principal: Principal = Depends(require_user),
    session: AsyncSession = Depends(get_session),
) -> MfaSetupOut:
    secret, uri, svg = service.begin_mfa_setup(principal.user)
    await session.commit()
    return MfaSetupOut(secret=secret, otpauth_uri=uri, qr_svg=svg)


@router.post(
    "/mfa/enable", response_model=MfaEnabledOut, dependencies=[Depends(rate_limit(MFA_LIMIT))]
)
async def mfa_enable(
    data: MfaCodeIn,
    response: Response,
    principal: Principal = Depends(require_user),
    session: AsyncSession = Depends(get_session),
    settings: Settings = Depends(get_settings),
) -> MfaEnabledOut:
    codes = await service.confirm_mfa_setup(session, settings, principal.user, data.code)
    # Upgrade this login to an MFA session; sign out everything else.
    await service.revoke_all_sessions(session, principal.id)
    issued = await service.start_session(session, settings, principal.user, ["pwd", "mfa"])
    await session.commit()
    set_session_cookies(response, settings, access=issued.access, refresh=issued.refresh)
    return MfaEnabledOut(recovery_codes=codes, user=await me_out(session, principal.user))


@router.post("/mfa/disable", response_model=MeOut, dependencies=[Depends(rate_limit(MFA_LIMIT))])
async def mfa_disable(
    data: MfaDisableIn,
    principal: Principal = Depends(require_user),
    session: AsyncSession = Depends(get_session),
    settings: Settings = Depends(get_settings),
) -> MeOut:
    await service.disable_mfa(session, settings, principal.user, data.password, data.code)
    await session.commit()
    return await me_out(session, principal.user)


@router.post(
    "/mfa/recovery-codes",
    response_model=RecoveryCodesOut,
    dependencies=[Depends(rate_limit(MFA_LIMIT))],
)
async def mfa_recovery_codes(
    data: MfaCodeIn,
    principal: Principal = Depends(require_user),
    session: AsyncSession = Depends(get_session),
    settings: Settings = Depends(get_settings),
) -> RecoveryCodesOut:
    await service.verify_second_factor(session, settings, principal.user, data.code, None)
    codes = await service.regenerate_recovery_codes(session, principal.user)
    await session.commit()
    return RecoveryCodesOut(recovery_codes=codes)
