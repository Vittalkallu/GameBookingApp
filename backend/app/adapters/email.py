"""Outbound message delivery behind a channel-agnostic interface.

`NotificationSender` is implemented per channel (email today; SMS/WhatsApp later).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from email.message import EmailMessage
from typing import Protocol

import aiosmtplib

from app.core.config import Settings


@dataclass(frozen=True)
class OutboundMessage:
    to: str
    subject: str
    text: str
    html: str | None = None
    headers: dict[str, str] = field(default_factory=dict)


class NotificationSender(Protocol):
    channel: str

    async def send(self, message: OutboundMessage) -> None: ...


class SmtpEmailSender:
    """SMTP delivery. In development this points at Mailpit (http://localhost:8025)."""

    channel = "email"

    def __init__(self, settings: Settings) -> None:
        self._s = settings

    async def send(self, message: OutboundMessage) -> None:
        msg = EmailMessage()
        msg["From"] = self._s.mail_from
        msg["To"] = message.to
        msg["Subject"] = message.subject
        for k, v in message.headers.items():
            msg[k] = v
        msg.set_content(message.text)
        if message.html:
            msg.add_alternative(message.html, subtype="html")
        await aiosmtplib.send(
            msg,
            hostname=self._s.smtp_host,
            port=self._s.smtp_port,
            username=self._s.smtp_username or None,
            password=self._s.smtp_password.get_secret_value() or None,
            start_tls=self._s.smtp_starttls,
            timeout=15,
        )


class MemorySender:
    """Collects messages in memory. Used by tests."""

    def __init__(self, channel: str = "email") -> None:
        self.channel = channel
        self.sent: list[OutboundMessage] = []
        self.fail_next = 0

    async def send(self, message: OutboundMessage) -> None:
        if self.fail_next:
            self.fail_next -= 1
            raise ConnectionError("simulated delivery failure")
        self.sent.append(message)
