"""Background jobs behind an interface. Default: APScheduler running in the API process.

Jobs must be idempotent and safe to run concurrently (use SELECT ... FOR UPDATE SKIP LOCKED),
so a later move to a separate worker or a distributed queue needs no logic changes.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Protocol

import structlog
from apscheduler.schedulers.asyncio import AsyncIOScheduler

log = structlog.get_logger(__name__)

JobFn = Callable[[], Awaitable[object]]


class JobScheduler(Protocol):
    def every(self, name: str, seconds: int, fn: JobFn) -> None: ...
    def start(self) -> None: ...
    async def shutdown(self) -> None: ...


class APSchedulerJobs:
    def __init__(self) -> None:
        # Interval jobs are re-registered on every start, so an in-memory job store suffices.
        self._scheduler = AsyncIOScheduler(timezone="UTC")

    def every(self, name: str, seconds: int, fn: JobFn) -> None:
        async def _run() -> None:
            try:
                await fn()
            except Exception:
                log.exception("job_failed", job=name)

        self._scheduler.add_job(
            _run,
            "interval",
            seconds=seconds,
            id=name,
            name=name,
            max_instances=1,
            coalesce=True,
            replace_existing=True,
        )

    def start(self) -> None:
        self._scheduler.start()
        log.info("scheduler_started", jobs=[j.id for j in self._scheduler.get_jobs()])

    async def shutdown(self) -> None:
        if self._scheduler.running:
            self._scheduler.shutdown(wait=False)

    @property
    def running(self) -> bool:
        return bool(self._scheduler.running)


class NoopJobs:
    """Used when JOBS_ENABLED=false (tests call job functions directly)."""

    def every(self, name: str, seconds: int, fn: JobFn) -> None:
        return None

    def start(self) -> None:
        return None

    async def shutdown(self) -> None:
        return None

    running = False
