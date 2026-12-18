"""Notification outbox: enqueue in-transaction, deliver from a background job."""

from __future__ import annotations

from datetime import timedelta
from pathlib import Path
from typing import Any

import structlog
from jinja2 import Environment, FileSystemLoader, StrictUndefined, select_autoescape
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.adapters.email import NotificationSender, OutboundMessage
from app.core.clock import utcnow
from app.core.config import get_settings
from app.modules.notifications.models import NotificationOutbox, OutboxStatus

log = structlog.get_logger(__name__)

TEMPLATE_DIR = Path(__file__).parent / "templates"
MAX_ATTEMPTS = 8

_env = Environment(
    loader=FileSystemLoader(TEMPLATE_DIR),
    autoescape=select_autoescape(["html"]),
    undefined=StrictUndefined,
    trim_blocks=True,
    lstrip_blocks=True,
)


def render_email(template: str, context: dict[str, Any]) -> tuple[str, str, str]:
    """Return (subject, text, html) for templates/<template>.{subject.txt,txt,html}."""
    ctx = {"app_name": "CourtBook", "app_url": get_settings().app_base_url, **context}
    subject = _env.get_template(f"{template}.subject.txt").render(ctx).strip()
    text = _env.get_template(f"{template}.txt").render(ctx)
    html = _env.get_template(f"{template}.html").render(ctx)
    return subject, text, html


async def enqueue_email(
    session: AsyncSession, *, to: str, template: str, context: dict[str, Any]
) -> NotificationOutbox:
    # Render once now so a broken template fails the request, not the background job.
    render_email(template, context)
    item = NotificationOutbox(
        channel="email",
        template=template,
        recipient=to,
        context=context,
        next_attempt_at=utcnow(),
    )
    session.add(item)
    return item


async def dispatch_pending(
    sessionmaker: async_sessionmaker[AsyncSession],
    senders: dict[str, NotificationSender],
    batch_size: int = 50,
) -> int:
    """Deliver due outbox messages. Safe to run concurrently (SKIP LOCKED). Returns count sent."""
    sent = 0
    async with sessionmaker() as session:
        rows = (
            await session.scalars(
                select(NotificationOutbox)
                .where(
                    NotificationOutbox.status == OutboxStatus.PENDING,
                    NotificationOutbox.next_attempt_at <= utcnow(),
                )
                .order_by(NotificationOutbox.next_attempt_at)
                .limit(batch_size)
                .with_for_update(skip_locked=True)
            )
        ).all()
        for item in rows:
            sender = senders.get(item.channel)
            item.attempts += 1
            try:
                if sender is None:
                    raise RuntimeError(f"no sender for channel {item.channel}")
                subject, text, html = render_email(item.template, item.context)
                await sender.send(
                    OutboundMessage(to=item.recipient, subject=subject, text=text, html=html)
                )
            except Exception as exc:
                item.last_error = f"{type(exc).__name__}: {exc}"[:1000]
                if item.attempts >= MAX_ATTEMPTS:
                    item.status = OutboxStatus.FAILED
                    log.error("notification_failed", id=str(item.id), template=item.template)
                else:
                    backoff = timedelta(seconds=min(30 * 2 ** (item.attempts - 1), 3600))
                    item.next_attempt_at = utcnow() + backoff
                    log.warning("notification_retry", id=str(item.id), attempts=item.attempts)
            else:
                item.status = OutboxStatus.SENT
                item.sent_at = utcnow()
                item.last_error = None
                sent += 1
                log.info("notification_sent", id=str(item.id), template=item.template)
        await session.commit()
    return sent
