from __future__ import annotations

import logging
from datetime import UTC, date, datetime, timedelta

import pytest

from app.core import clock as clock_mod
from app.core.clock import FrozenClock
from app.core.config import get_settings
from app.core.logging import redact_pii
from app.core.middleware import csrf_token_valid, new_csrf_token
from app.core.ratelimit import InMemoryRateLimiter, Limit
from app.core.security import (
    decode_jwt,
    decrypt_secret,
    encode_jwt,
    encrypt_secret,
    hash_password,
    verify_password,
)
from app.core.validators import age_on
from app.modules.notifications.service import render_email


def test_password_hash_roundtrip() -> None:
    h = hash_password("s3cret-passphrase")
    assert h.startswith("$argon2id$")
    assert verify_password(h, "s3cret-passphrase")
    assert not verify_password(h, "wrong")
    assert not verify_password(None, "anything")
    assert not verify_password("not-a-hash", "anything")


def test_jwt_type_and_expiry() -> None:
    clk = FrozenClock(datetime(2026, 1, 1, tzinfo=UTC))
    clock_mod.set_clock(clk)
    tok = encode_jwt({"sub": "u1", "typ": "access"}, timedelta(minutes=10))
    assert decode_jwt(tok, expected_type="access") is not None
    assert decode_jwt(tok, expected_type="mfa") is None
    clk.advance(timedelta(minutes=10))
    assert decode_jwt(tok, expected_type="access") is None
    assert decode_jwt(tok + "x", expected_type="access") is None


def test_secret_encryption() -> None:
    ct = encrypt_secret("JBSWY3DPEHPK3PXP")
    assert "JBSWY3DPEHPK3PXP" not in ct
    assert decrypt_secret(ct) == "JBSWY3DPEHPK3PXP"
    assert decrypt_secret("garbage") is None


@pytest.mark.parametrize(
    ("dob", "today", "age"),
    [
        (date(2008, 12, 17), date(2026, 12, 17), 18),
        (date(2008, 12, 18), date(2026, 12, 17), 17),
        (date(2008, 2, 29), date(2026, 2, 28), 17),  # leap-day birthday
        (date(2008, 2, 29), date(2026, 3, 1), 18),
    ],
)
def test_age(dob: date, today: date, age: int) -> None:
    assert age_on(dob, today) == age


def test_csrf_token_signature() -> None:
    s = get_settings()
    t = new_csrf_token(s)
    assert csrf_token_valid(s, t)
    nonce, _ = t.rsplit(".", 1)
    assert not csrf_token_valid(s, f"{nonce}.deadbeef")
    assert not csrf_token_valid(s, None)
    assert not csrf_token_valid(s, "nodot")


def test_rate_limiter_window() -> None:
    rl = InMemoryRateLimiter()
    lim = Limit("t", 2, 60)
    assert rl.hit(lim, "k")[0]
    assert rl.hit(lim, "k")[0]
    allowed, retry = rl.hit(lim, "k")
    assert not allowed and retry > 0
    assert rl.hit(lim, "other")[0]


def test_log_redaction() -> None:
    event = {
        "event": "login for bob@example.com",
        "email": "bob@example.com",
        "password": "hunter2",
        "user_id": "123",
        "membership_id": "m1",
        "status_code": 200,
        "refresh_token": "abc",
        "client_ip": "1.2.3.4",
    }
    out = redact_pii(logging.getLogger(), "info", dict(event))
    assert out["event"] == "login for [email]"
    assert out["email"] == "[redacted]"
    assert out["password"] == "[redacted]"
    assert out["refresh_token"] == "[redacted]"
    assert out["client_ip"] == "[redacted]"
    assert out["user_id"] == "123"
    assert out["membership_id"] == "m1"
    assert out["status_code"] == 200


def test_email_templates_render() -> None:
    subject, text, html = render_email(
        "verify_email", {"name": "<script>x</script>", "url": "https://a/b", "expires_hours": 48}
    )
    assert "Confirm your email" in subject
    assert "https://a/b" in text
    assert "<script>" not in html  # HTML is autoescaped
