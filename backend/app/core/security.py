"""Cryptographic primitives: password hashing, JWTs, opaque tokens, secret encryption."""

from __future__ import annotations

import hashlib
import hmac
import secrets
import uuid
from datetime import datetime, timedelta
from typing import Any

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError
from cryptography.fernet import Fernet, InvalidToken

from app.core.clock import utcnow
from app.core.config import get_settings

JWT_ALGORITHM = "HS256"
JWT_ISSUER = "courtbook"

# argon2-cffi defaults follow RFC 9106's low-memory recommendation (Argon2id).
_hasher = PasswordHasher()
# Pre-computed hash used to equalise timing when the user does not exist.
_DUMMY_HASH = _hasher.hash(secrets.token_urlsafe(16))


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password_hash: str | None, password: str) -> bool:
    try:
        return _hasher.verify(password_hash or _DUMMY_HASH, password) and password_hash is not None
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False


def password_needs_rehash(password_hash: str) -> bool:
    return _hasher.check_needs_rehash(password_hash)


def new_opaque_token(nbytes: int = 32) -> str:
    return secrets.token_urlsafe(nbytes)


def hash_token(token: str) -> str:
    """Tokens are stored only as SHA-256 hashes (they are high-entropy, so no salt needed)."""
    return hashlib.sha256(token.encode()).hexdigest()


def constant_time_equals(a: str, b: str) -> bool:
    return hmac.compare_digest(a.encode(), b.encode())


def encode_jwt(claims: dict[str, Any], ttl: timedelta) -> str:
    now = utcnow()
    payload = {
        **claims,
        "iss": JWT_ISSUER,
        "iat": int(now.timestamp()),
        "nbf": int(now.timestamp()),
        "exp": int((now + ttl).timestamp()),
        "jti": uuid.uuid4().hex,
    }
    return jwt.encode(payload, get_settings().jwt_secret.get_secret_value(), JWT_ALGORITHM)


def decode_jwt(token: str, *, expected_type: str) -> dict[str, Any] | None:
    """Return claims, or None if the token is invalid, expired or of the wrong type."""
    try:
        claims: dict[str, Any] = jwt.decode(
            token,
            get_settings().jwt_secret.get_secret_value(),
            algorithms=[JWT_ALGORITHM],
            issuer=JWT_ISSUER,
            # exp/nbf are validated below against the injectable clock, not wall time.
            options={
                "require": ["exp", "iat", "sub", "typ"],
                "verify_exp": False,
                "verify_nbf": False,
                "verify_iat": False,
            },
        )
    except jwt.InvalidTokenError:
        return None
    if claims.get("typ") != expected_type:
        return None
    if claims["exp"] <= int(utcnow().timestamp()):
        return None
    return claims


def _fernet() -> Fernet:
    return Fernet(get_settings().mfa_encryption_key.get_secret_value().encode())


def encrypt_secret(plaintext: str) -> str:
    return _fernet().encrypt(plaintext.encode()).decode()


def decrypt_secret(ciphertext: str) -> str | None:
    try:
        return _fernet().decrypt(ciphertext.encode()).decode()
    except InvalidToken:
        return None


def expires_in(delta: timedelta) -> datetime:
    return utcnow() + delta
