from __future__ import annotations

import asyncio
from datetime import timedelta

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.repositories import job_repository as jobs
from app.repositories.job_repository import ClaimedJob
from app.workers.runner import HandlerRegistry, PermanentJobError, Worker

pytestmark = pytest.mark.integration

Factory = async_sessionmaker[AsyncSession]


async def _row(factory: Factory, job_id: int) -> dict[str, object]:
    async with factory() as s:
        r = (await s.execute(text("SELECT * FROM jobs WHERE id = :id"), {"id": job_id})).mappings()
        return dict(r.one())


async def _enqueue(factory: Factory, kind: str = "test.kind", **kw: object) -> int | None:
    async with factory() as s, s.begin():
        return await jobs.enqueue(s, kind, {"n": 1}, **kw)  # type: ignore[arg-type]


async def test_idempotency_key_prevents_duplicates(session_factory: Factory):
    first = await _enqueue(session_factory, idempotency_key="sync:acct-1:42")
    second = await _enqueue(session_factory, idempotency_key="sync:acct-1:42")
    assert first is not None
    assert second is None


async def test_enqueue_is_transactional(session_factory: Factory):
    async with session_factory() as s, s.begin():
        job_id = await jobs.enqueue(s, "test.kind", {})
        await s.rollback()
    async with session_factory() as s:
        count = (await s.execute(text("SELECT count(*) FROM jobs"))).scalar()
    assert job_id is not None
    assert count == 0


async def test_claim_respects_kind_and_run_after(session_factory: Factory):
    await _enqueue(session_factory, kind="other.kind")
    await _enqueue(session_factory, delay=timedelta(hours=1))
    async with session_factory() as s, s.begin():
        assert await jobs.claim(s, "w1", ["test.kind"]) == []


async def test_concurrent_claims_never_return_the_same_job(session_factory: Factory):
    for _ in range(20):
        await _enqueue(session_factory)

    async def claim_all(worker: str) -> list[int]:
        got: list[int] = []
        while True:
            async with session_factory() as s, s.begin():
                batch = await jobs.claim(s, worker, ["test.kind"], limit=2)
            if not batch:
                return got
            got.extend(j.id for j in batch)

    results = await asyncio.gather(*(claim_all(f"w{i}") for i in range(4)))
    claimed = [j for r in results for j in r]
    assert len(claimed) == 20
    assert len(set(claimed)) == 20


async def test_failure_requeues_with_backoff_then_dies(session_factory: Factory):
    job_id = await _enqueue(session_factory, max_attempts=2)
    assert job_id is not None

    async with session_factory() as s, s.begin():
        [job] = await jobs.claim(s, "w1", ["test.kind"])
        status = await jobs.mark_failed(s, job, RuntimeError("boom"))
    assert status.value == "queued"
    row = await _row(session_factory, job_id)
    assert row["attempts"] == 1
    assert row["last_error"] == "RuntimeError: boom"

    # Make it due now, fail again → dead (max_attempts reached).
    async with session_factory() as s, s.begin():
        await s.execute(text("UPDATE jobs SET run_after = now() WHERE id = :id"), {"id": job_id})
        [job] = await jobs.claim(s, "w1", ["test.kind"])
        status = await jobs.mark_failed(s, job, RuntimeError("boom again"))
    assert status.value == "dead"
    row = await _row(session_factory, job_id)
    assert row["status"] == "dead"
    assert row["finished_at"] is not None


async def test_reclaim_stale_running_jobs(session_factory: Factory):
    job_id = await _enqueue(session_factory)
    async with session_factory() as s, s.begin():
        await jobs.claim(s, "crashed-worker", ["test.kind"])
        await s.execute(
            text("UPDATE jobs SET locked_at = now() - interval '1 hour' WHERE id = :id"),
            {"id": job_id},
        )
    async with session_factory() as s, s.begin():
        assert await jobs.reclaim_stale(s, timedelta(minutes=10)) == 1
    row = await _row(session_factory, job_id)
    assert row["status"] == "queued"
    assert row["locked_by"] is None


async def test_worker_runs_handler_and_records_outcomes(session_factory: Factory):
    registry = HandlerRegistry()
    seen: list[dict[str, object]] = []

    @registry.register("test.ok")
    async def ok(session: AsyncSession, job: ClaimedJob) -> None:
        seen.append(job.payload)

    @registry.register("test.permanent")
    async def permanent(session: AsyncSession, job: ClaimedJob) -> None:
        raise PermanentJobError("payload invalid")

    ok_id = await _enqueue(session_factory, kind="test.ok")
    bad_id = await _enqueue(session_factory, kind="test.permanent")
    ignored_id = await _enqueue(session_factory, kind="test.unregistered")

    worker = Worker(session_factory=session_factory, registry=registry, worker_id="w-test")
    while await worker.run_once():
        pass

    assert seen == [{"n": 1}]
    assert (await _row(session_factory, ok_id))["status"] == "succeeded"  # type: ignore[arg-type]
    assert (await _row(session_factory, bad_id))["status"] == "dead"  # type: ignore[arg-type]
    assert (await _row(session_factory, ignored_id))["status"] == "queued"  # type: ignore[arg-type]


async def test_handler_db_writes_roll_back_on_failure(session_factory: Factory):
    registry = HandlerRegistry()

    @registry.register("test.partial")
    async def partial(session: AsyncSession, job: ClaimedJob) -> None:
        await session.execute(
            text(
                "INSERT INTO users (id, google_sub, primary_email) "
                "VALUES (gen_random_uuid(), 'sub-1', 'a@example.com')"
            )
        )
        raise RuntimeError("fails after writing")

    await _enqueue(session_factory, kind="test.partial")
    worker = Worker(session_factory=session_factory, registry=registry)
    await worker.run_once()
    async with session_factory() as s:
        assert (await s.execute(text("SELECT count(*) FROM users"))).scalar() == 0


async def test_duplicate_handler_registration_rejected():
    registry = HandlerRegistry()

    @registry.register("x")
    async def a(session: AsyncSession, job: ClaimedJob) -> None: ...

    with pytest.raises(ValueError, match="already registered"):

        @registry.register("x")
        async def b(session: AsyncSession, job: ClaimedJob) -> None: ...
