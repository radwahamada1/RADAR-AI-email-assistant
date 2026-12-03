"""Worker loop: claims jobs, dispatches them to registered handlers, records outcomes.

Each phase registers its own handlers (Phase 2: Gmail sync; Phase 3/4: processing; Phase 7:
reminders). A worker only claims kinds it has a handler for, so deploying a worker that lacks a
handler never consumes those jobs.

Handlers must be idempotent: a job can run more than once (crash after side effect, before
``mark_succeeded``).
"""

from __future__ import annotations

import asyncio
import contextlib
import os
import socket
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import timedelta

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.logging import get_logger
from app.repositories import job_repository as jobs
from app.repositories.job_repository import ClaimedJob

log = get_logger("radar.worker")

Handler = Callable[[AsyncSession, ClaimedJob], Awaitable[None]]


class PermanentJobError(Exception):
    """Raise from a handler when retrying cannot help (e.g. invalid payload)."""


@dataclass
class HandlerRegistry:
    _handlers: dict[str, Handler] = field(default_factory=dict)

    def register(self, kind: str) -> Callable[[Handler], Handler]:
        def decorator(fn: Handler) -> Handler:
            if kind in self._handlers:
                raise ValueError(f"handler already registered for {kind!r}")
            self._handlers[kind] = fn
            return fn

        return decorator

    def get(self, kind: str) -> Handler | None:
        return self._handlers.get(kind)

    @property
    def kinds(self) -> list[str]:
        return sorted(self._handlers)


@dataclass(frozen=True)
class PeriodicTask:
    """Work the worker runs on a fixed interval, each run in its own transaction.

    Enqueue-only tasks should use time-bucketed idempotency keys so that several workers
    running the same schedule do not create duplicate jobs.
    """

    name: str
    interval_s: float
    fn: Callable[[AsyncSession], Awaitable[None]]


def default_worker_id() -> str:
    return f"{socket.gethostname()}:{os.getpid()}"


@dataclass
class Worker:
    session_factory: async_sessionmaker[AsyncSession]
    registry: HandlerRegistry
    worker_id: str = field(default_factory=default_worker_id)
    poll_interval_s: float = 1.0
    stale_after: timedelta = timedelta(minutes=10)
    reclaim_every_s: float = 60.0
    periodic: list[PeriodicTask] = field(default_factory=list)
    _stopping: asyncio.Event = field(default_factory=asyncio.Event)
    _next_run: dict[str, float] = field(default_factory=dict)

    def stop(self) -> None:
        self._stopping.set()

    async def run_once(self) -> bool:
        """Claim and process at most one job. Returns True if a job was processed."""
        async with self.session_factory() as session, session.begin():
            claimed = await jobs.claim(session, self.worker_id, self.registry.kinds, limit=1)
        if not claimed:
            return False
        await self._process(claimed[0])
        return True

    async def _process(self, job: ClaimedJob) -> None:
        handler = self.registry.get(job.kind)
        bound = log.bind(job_id=job.id, kind=job.kind, attempt=job.attempts)
        if handler is None:  # pragma: no cover — claim() filters by registered kinds
            return
        try:
            async with self.session_factory() as session, session.begin():
                await handler(session, job)
                await jobs.mark_succeeded(session, job.id)
            bound.info("job_succeeded")
        except Exception as exc:
            retryable = not isinstance(exc, PermanentJobError)
            async with self.session_factory() as session, session.begin():
                status = await jobs.mark_failed(session, job, exc, retryable=retryable)
            bound.warning("job_failed", error_type=type(exc).__name__, new_status=status.value)
            if os.environ.get("RADAR_DEBUG_JOB_TRACEBACKS"):  # test diagnostics only
                import traceback

                traceback.print_exception(exc)

    async def reclaim(self) -> int:
        async with self.session_factory() as session, session.begin():
            count = await jobs.reclaim_stale(session, self.stale_after)
        if count:
            log.warning("jobs_reclaimed", count=count)
        return count

    async def run_periodic(self, now: float) -> None:
        for task in self.periodic:
            if now < self._next_run.get(task.name, 0.0):
                continue
            self._next_run[task.name] = now + task.interval_s
            try:
                async with self.session_factory() as session, session.begin():
                    await task.fn(session)
            except Exception as exc:
                log.error("periodic_task_failed", task=task.name, error_type=type(exc).__name__)

    async def run_forever(self) -> None:
        log.info("worker_started", worker_id=self.worker_id, kinds=self.registry.kinds)
        loop = asyncio.get_running_loop()
        next_reclaim = 0.0
        while not self._stopping.is_set():
            try:
                if loop.time() >= next_reclaim:
                    await self.reclaim()
                    next_reclaim = loop.time() + self.reclaim_every_s
                await self.run_periodic(loop.time())
                processed = await self.run_once()
            except Exception as exc:
                log.error("worker_loop_error", error_type=type(exc).__name__)
                processed = False
            if not processed:
                with contextlib.suppress(TimeoutError):
                    await asyncio.wait_for(self._stopping.wait(), timeout=self.poll_interval_s)
        log.info("worker_stopped", worker_id=self.worker_id)
