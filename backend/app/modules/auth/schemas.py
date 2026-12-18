from __future__ import annotations

from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, EmailStr, Field, StringConstraints

from app.core.validators import DateOfBirth
from app.modules.users.schemas import MeOut

PASSWORD_MIN = 10
PASSWORD_MAX = 128

# Tiny deny-list of the most common passwords that satisfy the length rule.
_COMMON = {
    "password123",
    "password1234",
    "1234567890",
    "qwertyuiop",
    "iloveyou12",
    "letmein123",
    "welcome123",
    "abc1234567",
    "passw0rd123",
    "football12",
    "pickleball",
    "badminton1",
    "0987654321",
    "1q2w3e4r5t",
    "qwerty1234",
}


def _check_password(v: str) -> str:
    if v.lower() in _COMMON:
        raise ValueError("This password is too common. Choose something harder to guess.")
    if len(set(v)) < 4:
        raise ValueError("This password is too repetitive.")
    return v


Password = Annotated[
    str,
    StringConstraints(min_length=PASSWORD_MIN, max_length=PASSWORD_MAX),
    AfterValidator(_check_password),
]
Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
Token = Annotated[str, StringConstraints(min_length=16, max_length=256)]


class _In(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=False)


class SignupIn(_In):
    email: EmailStr
    password: Password
    full_name: Name
    date_of_birth: DateOfBirth
    accept_terms_version: str = Field(max_length=32)
    accept_privacy_version: str = Field(max_length=32)


class LoginIn(_In):
    email: EmailStr
    password: str = Field(min_length=1, max_length=PASSWORD_MAX)


class EmailIn(_In):
    email: EmailStr


class TokenIn(_In):
    token: Token


class ResetPasswordIn(_In):
    token: Token
    new_password: Password


class ChangePasswordIn(_In):
    current_password: str = Field(min_length=1, max_length=PASSWORD_MAX)
    new_password: Password


class MfaCodeIn(_In):
    code: Annotated[str, StringConstraints(strip_whitespace=True, pattern=r"^\d{6}$")]


class MfaChallengeIn(_In):
    code: Annotated[str | None, StringConstraints(strip_whitespace=True, pattern=r"^\d{6}$")] = None
    recovery_code: Annotated[
        str | None, StringConstraints(strip_whitespace=True, min_length=8, max_length=32)
    ] = None


class MfaDisableIn(_In):
    password: str = Field(min_length=1, max_length=PASSWORD_MAX)
    code: Annotated[str, StringConstraints(strip_whitespace=True, pattern=r"^\d{6}$")]


class MfaSetupOut(BaseModel):
    secret: str
    otpauth_uri: str
    qr_svg: str


class RecoveryCodesOut(BaseModel):
    recovery_codes: list[str]


class LoginOut(BaseModel):
    status: Literal["ok", "mfa_required"]
    user: MeOut | None = None


class MfaEnabledOut(BaseModel):
    recovery_codes: list[str]
    user: MeOut


class ProvidersOut(BaseModel):
    google: bool


class CsrfOut(BaseModel):
    csrf_token: str


class MessageOut(BaseModel):
    message: str
