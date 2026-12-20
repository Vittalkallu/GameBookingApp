"""FastAPI application factory."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import structlog
from fastapi import APIRouter, FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.adapters.email import NotificationSender, SmtpEmailSender
from app.adapters.geocoding import build_geocoder
from app.adapters.storage import build_storage
from app.core.config import Settings, get_settings
from app.core.db import dispose_engine, get_sessionmaker
from app.core.errors import install_error_handlers
from app.core.logging import configure_logging
from app.core.middleware import CSRF_HEADER, install_middleware
from app.jobs.scheduler import APSchedulerJobs, JobScheduler, NoopJobs
from app.modules.admin.router import router as admin_router
from app.modules.auth.google import router as google_router
from app.modules.auth.router import router as auth_router
from app.modules.bookings.router import facility_router as facility_bookings_router
from app.modules.bookings.router import router as bookings_router
from app.modules.bookings.service import expire_holds
from app.modules.courts.router import router as courts_router
from app.modules.discovery.router import router as discovery_router
from app.modules.facilities.admin_router import router as admin_facilities_router
from app.modules.facilities.router import invites_router, media_router
from app.modules.facilities.router import router as facilities_router
from app.modules.health.router import router as health_router
from app.modules.legal.router import router as legal_router
from app.modules.notifications.service import dispatch_pending
from app.modules.pricing.router import router as pricing_router
from app.modules.users.router import router as me_router

log = structlog.get_logger("app")


def build_senders(settings: Settings) -> dict[str, NotificationSender]:
    return {"email": SmtpEmailSender(settings)}


def register_jobs(app: FastAPI, jobs: JobScheduler) -> None:
    async def deliver_notifications() -> None:
        await dispatch_pending(get_sessionmaker(), app.state.senders)

    async def expire_booking_holds() -> None:
        await expire_holds(get_sessionmaker())

    jobs.every("deliver_notifications", 5, deliver_notifications)
    jobs.every("expire_booking_holds", 30, expire_booking_holds)


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    configure_logging(settings)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        app.state.jobs.start()
        log.info("startup", env=settings.app_env)
        yield
        await app.state.jobs.shutdown()
        await dispose_engine()

    app = FastAPI(
        title="CourtBook API",
        version="0.1.0",
        description="Court booking marketplace. All money in integer minor units; times UTC.",
        lifespan=lifespan,
        docs_url="/docs",
        redoc_url="/redoc",
        openapi_url="/openapi.json",
    )
    app.state.settings = settings
    app.state.senders = build_senders(settings)
    app.state.storage = build_storage(settings)
    app.state.geocoder = build_geocoder(settings)
    app.state.jobs = APSchedulerJobs() if settings.jobs_enabled else NoopJobs()
    register_jobs(app, app.state.jobs)

    install_error_handlers(app)
    install_middleware(
        app, settings, csrf_exempt_prefixes=(f"{settings.api_prefix}/payments/webhooks",)
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
        allow_headers=["Content-Type", CSRF_HEADER, "X-Request-ID"],
        expose_headers=["X-Request-ID", "Retry-After"],
        max_age=600,
    )

    api = APIRouter(prefix=settings.api_prefix)
    for r in (
        auth_router,
        google_router,
        me_router,
        legal_router,
        admin_router,
        admin_facilities_router,
        facilities_router,
        invites_router,
        courts_router,
        pricing_router,
        discovery_router,
        bookings_router,
        facility_bookings_router,
        media_router,
        health_router,
    ):
        api.include_router(r)
    app.include_router(api)
    return app


app = create_app()
