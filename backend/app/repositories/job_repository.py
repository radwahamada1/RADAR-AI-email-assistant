"""SQL for the Postgres-backed job queue.

Design (decision recorded in docs/ARCHITECTURE.md §4):
- ``enqueue`` runs inside the caller's transaction, so a job exists if and only if the data
  change that produced it was committed (no outbox needed).
- ``claim`` uses ``FOR UPDATE SKIP LOCKED`` so many workers can poll without blocking each other
  or double-processing a job.
- Failed jobs are retried with capped exponential backoff + jitter, then marked ``dead``.
- Jobs locked by a crashed worker are returned to the queue by ``reclaim_stale``.
"""

from __future__ import annotations

import json
import random
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import timedelta
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.logging import scrub
from app.models.job import JobStatus

_MAX_ERROR_CHARS = 500
BACKOFF_BASE_S = 5.0
BACKOFF_CAP_S = 3600.0


@dataclass(frozen=True, slots=True)
class ClaimedJob:
    id: int
    kind: str
    payload: dict[str, Any]
    attempts: int
    max_attempts: int
    user_id: uuid.UUID | None


def backoff_delay(attempts: int, rng: random.Random | None = None) -> timedelta:
    """Delay before retry number ``attempts`` (1-based): base * 2^(n-1), capped, ±25% jitter."""
    rng = rng or random.Random()  # noqa: S311 — jitter, not security
    raw = min(BACKOFF_CAP_S, BACKOFF_BASE_S * (2 ** max(0, attempts - 1)))
    return timedelta(seconds=raw * rng.uniform(0.75, 1.25))


def safe_error_text(exc: BaseException) -> str:
    """Exception summary safe to persist: type name + scrubbed, truncated message."""
    message = str(scrub(str(exc)))
    return f"{type(exc).__name__}: {message}"[:_MAX_ERROR_CHARS]


async def enqueue(
    session: AsyncSession,
    kind: str,
    payload: dict[str, Any] | None = None,
    *,
    user_id: uuid.UUID | None = None,
    idempotency_key: str | None = None,
    delay: timedelta | None = None,
    max_attempts: int = 5,
) -> int | None:
    """Insert a job. Returns its id, or ``None`` if ``idempotency_key`` already exists."""
    result = await session.execute(
        text(
            """
            INSERT INTO jobs (kind, payload, user_id, idempotency_key, max_attempts, run_after)
            VALUES (:kind, CAST(:payload AS jsonb), :user_id, :key, :max_attempts,
                    now() + make_interval(secs => :delay_s))
            ON CONFLICT (idempotency_key) DO NOTHING
            RETURNING id
            """
        ),
        {
            "kind": kind,
            "payload": _json(payload or {}),
            "user_id": user_id,
            "key": idempotency_key,
            "max_attempts": max_attempts,
            "delay_s": delay.total_seconds() if delay else 0.0,
        },
    )
    row = result.first()
    return int(row[0]) if row else None


async def claim(
    session: AsyncSession, worker_id: str, kinds: Sequence[str], limit: int = 1
) -> list[ClaimedJob]:
    """Atomically lock up to ``limit`` due jobs of the given kinds for this worker."""
    if not kinds:
        return []
    result = await session.execute(
        text(
            """
            UPDATE jobs
               SET status = 'running', locked_at = now(), locked_by = :worker,
                   attempts = attempts + 1, updated_at = now()
             WHERE id IN (
                   SELECT id FROM jobs
                    WHERE status = 'queued' AND run_after <= now() AND kind = ANY(:kinds)
                    ORDER BY run_after, id
                    FOR UPDATE SKIP LOCKED
                    LIMIT :limit)
         RETURNING id, kind, payload, attempts, max_attempts, user_id
            """
        ),
        {"worker": worker_id, "kinds": list(kinds), "limit": limit},
    )
    return [
        ClaimedJob(
            id=r.id,
            kind=r.kind,
            payload=r.payload,
            attempts=r.attempts,
            max_attempts=r.max_attempts,
            user_id=r.user_id,
        )
        for r in result
    ]


async def mark_succeeded(session: AsyncSession, job_id: int) -> None:
    await session.execute(
        text(
            """
            UPDATE jobs SET status = 'succeeded', finished_at = now(), locked_at = NULL,
                   locked_by = NULL, last_error = NULL, updated_at = now()
             WHERE id = :id AND status = 'running'
            """
        ),
        {"id": job_id},
    )


async def mark_failed(
    session: AsyncSession, job: ClaimedJob, exc: BaseException, *, retryable: bool = True
) -> JobStatus:
    """Record a failure; requeue with backoff or mark dead. Returns the new status."""
    exhausted = job.attempts >= job.max_attempts
    new_status = JobStatus.DEAD if (exhausted or not retryable) else JobStatus.QUEUED
    delay = backoff_delay(job.attempts) if new_status is JobStatus.QUEUED else timedelta(0)
    await session.execute(
        text(
            """
            UPDATE jobs
               SET status = :status, last_error = :err, locked_at = NULL, locked_by = NULL,
                   run_after = now() + make_interval(secs => :delay_s),
                   finished_at = CASE WHEN :is_dead THEN now() ELSE NULL END,
                   updated_at = now()
             WHERE id = :id AND status = 'running'
            """
        ),
        {
            "id": job.id,
            "status": new_status.value,
            "is_dead": new_status is JobStatus.DEAD,
            "err": safe_error_text(exc),
            "delay_s": delay.total_seconds(),
        },
    )
    return new_status


async def reclaim_stale(session: AsyncSession, older_than: timedelta) -> int:
    """Requeue jobs whose worker stopped heartbeating (crash, OOM, redeploy)."""
    result = await session.execute(
        text(
            """
            UPDATE jobs
               SET status = CASE WHEN attempts >= max_attempts THEN 'dead' ELSE 'queued' END,
                   locked_at = NULL, locked_by = NULL, updated_at = now(),
                   last_error = 'WorkerLost: job lock expired'
             WHERE status = 'running'
               AND locked_at < now() - make_interval(secs => :secs)
            """
        ),
        {"secs": older_than.total_seconds()},
    )
    return int(getattr(result, "rowcount", 0) or 0)


def _json(value: dict[str, Any]) -> str:
    return json.dumps(value, separators=(",", ":"), sort_keys=True)
