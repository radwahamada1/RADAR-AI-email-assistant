"""Worker job handlers (Gmail sync, AI analysis, purge) and periodic tasks. Payloads carry ids
only; handlers are idempotent."""

from __future__ import annotations

import time
import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.llm import LLMGateway
from app.core.config import Settings
from app.core.errors import AppError
from app.integrations.gmail.client import GmailAuthError
from app.models import AuthSession, Conversation, Email, Job, OAuthState
from app.repositories import account_repository as accounts
from app.repositories import email_repository as emails
from app.repositories import intelligence_repository as intel
from app.repositories import job_repository as jobs
from app.repositories.job_repository import ClaimedJob
from app.services import notifications, triage
from app.services.cleanup import CLEANUP_JOB, CleanupService
from app.services.cleanup import due_accounts as cleanup_due_accounts
from app.services.google_access import AccountReauthRequired, GoogleAccess
from app.services.processing import ANALYZE_JOB, Processor
from app.services.rule_extraction import RULES_VERSION
from app.services.sync_service import (
    INCREMENTAL_SYNC,
    INITIAL_SYNC,
    INITIAL_SYNC_PAGE,
    PURGE_ACCOUNT,
    SyncService,
)
from app.workers.runner import HandlerRegistry, PeriodicTask, PermanentJobError


def _uuid(job: ClaimedJob, key: str) -> uuid.UUID:
    try:
        return uuid.UUID(str(job.payload[key]))
    except (KeyError, ValueError) as exc:
        raise PermanentJobError(f"invalid {key} in payload") from exc


def register_gmail_handlers(
    registry: HandlerRegistry,
    settings: Settings,
    access: GoogleAccess,
    llm: LLMGateway | None = None,
) -> None:
    async def run(session: AsyncSession, job: ClaimedJob, step: str) -> None:
        account_id = _uuid(job, "account_id")
        service = SyncService(session, settings, access, llm)
        try:
            if step == "initial":
                await service.start_initial_sync(account_id)
            elif step == "page":
                await service.initial_sync_page(
                    account_id,
                    page_token=job.payload.get("page_token"),
                    fetched=int(job.payload.get("fetched", 0)),
                    run=str(job.payload.get("run", "0")),
                )
            else:
                await service.incremental_sync(account_id)
        except (AccountReauthRequired, GmailAuthError):
            # Not retryable: pause the account until the user reconnects. The job succeeds.
            await service.mark_reauth_required(account_id)

    @registry.register(INITIAL_SYNC)
    async def initial_sync(session: AsyncSession, job: ClaimedJob) -> None:
        await run(session, job, "initial")

    @registry.register(INITIAL_SYNC_PAGE)
    async def initial_sync_page(session: AsyncSession, job: ClaimedJob) -> None:
        await run(session, job, "page")

    @registry.register(INCREMENTAL_SYNC)
    async def incremental_sync(session: AsyncSession, job: ClaimedJob) -> None:
        await run(session, job, "incremental")

    @registry.register(ANALYZE_JOB)
    async def analyze_email(session: AsyncSession, job: ClaimedJob) -> None:
        processor = Processor(session, settings, access, llm)
        mode = job.payload.get("mode")
        await processor.analyze(
            _uuid(job, "email_id"), classify_only=mode == "classify", rules_only=mode == "rules"
        )

    @registry.register(CLEANUP_JOB)
    async def cleanup_run(session: AsyncSession, job: ClaimedJob) -> None:
        account = await accounts.get_by_id(session, _uuid(job, "account_id"))
        if account is None or account.status != "active":
            return
        try:
            await CleanupService(session, access).run(account.user_id, account, trigger="scheduled")
        except AppError as exc:  # turned off meanwhile, or permission removed: not retryable
            raise PermanentJobError(exc.code) from exc

    @registry.register(PURGE_ACCOUNT)
    async def purge_account(session: AsyncSession, job: ClaimedJob) -> None:
        account_id = _uuid(job, "account_id")
        account = await accounts.lock_by_id(session, account_id)
        if account is None or account.status != "disconnected":
            return  # reconnected before the purge ran: keep the data
        await emails.purge_account(session, account_id)


def gmail_periodic_tasks(settings: Settings) -> list[PeriodicTask]:
    async def schedule_incremental(session: AsyncSession) -> None:
        bucket = int(time.time() // settings.sync_interval_s)
        for account_id in await accounts.active_account_ids(session):
            await jobs.enqueue(
                session,
                INCREMENTAL_SYNC,
                {"account_id": str(account_id)},
                idempotency_key=f"{INCREMENTAL_SYNC}:{account_id}:periodic:{bucket}",
            )

    async def classify_backlog(session: AsyncSession) -> None:
        """Emails synced before the classifier existed (or while it was unavailable)."""
        for email_id in await intel.unclassified_email_ids(session, limit=200):
            await jobs.enqueue(
                session,
                ANALYZE_JOB,
                {"email_id": str(email_id), "mode": "classify"},
                idempotency_key=f"{ANALYZE_JOB}:{email_id}:classify",
            )

    async def cleanup(session: AsyncSession) -> None:
        now = datetime.now(UTC)
        await session.execute(
            delete(OAuthState).where(OAuthState.expires_at < now - timedelta(days=1))
        )
        await session.execute(
            delete(Job).where(
                Job.status.in_(["succeeded", "dead"]),
                Job.updated_at < now - timedelta(days=settings.retention_jobs_days),
            )
        )
        await session.execute(
            delete(AuthSession).where(
                (AuthSession.expires_at < now)
                | (AuthSession.revoked_at < now - timedelta(days=settings.retention_sessions_days))
                | (AuthSession.rotated_at < now - timedelta(days=settings.retention_sessions_days))
            )
        )
        await session.execute(
            delete(Conversation).where(
                Conversation.updated_at
                < now - timedelta(days=settings.retention_conversations_days)
            )
        )

    async def reminders(session: AsyncSession) -> None:
        await notifications.generate_reminders(session)

    async def rules_backfill(session: AsyncSession) -> None:
        """Run the rule extractor over mail synced before it existed (bounded: sync window,
        100 emails per pass). Promotional/social mail never yields tasks, so it is marked
        processed without fetching its body."""
        window = datetime.now(UTC) - timedelta(days=settings.sync_window_days)
        await session.execute(
            update(Email)
            .where(
                Email.rules_version.is_(None),
                Email.gmail_label_ids.overlap(
                    ["CATEGORY_PROMOTIONS", "CATEGORY_SOCIAL", "SPAM", "TRASH"]
                ),
            )
            .values(rules_version=RULES_VERSION)
        )
        rows = await session.execute(
            select(Email.id)
            .where(Email.rules_version.is_(None), Email.internal_date >= window)
            .order_by(Email.internal_date.desc())
            .limit(100)
        )
        for email_id in rows.scalars():
            await jobs.enqueue(
                session,
                ANALYZE_JOB,
                {"email_id": str(email_id), "mode": "rules"},
                idempotency_key=f"{ANALYZE_JOB}:{email_id}:{RULES_VERSION}",
            )

    async def schedule_cleanup(session: AsyncSession) -> None:
        day = datetime.now(UTC).strftime("%Y%m%d")
        for user_id, account_id in await cleanup_due_accounts(session):
            await jobs.enqueue(
                session,
                CLEANUP_JOB,
                {"account_id": str(account_id)},
                user_id=user_id,
                idempotency_key=f"{CLEANUP_JOB}:{account_id}:{day}",
            )

    async def low_priority_suggestions(session: AsyncSession) -> None:
        await triage.run_for_all(session)

    async def urgency(session: AsyncSession) -> None:
        await triage.refresh_urgency(session)

    return [
        PeriodicTask("rules.backfill", 120, rules_backfill),
        PeriodicTask("cleanup.schedule", 3600, schedule_cleanup),
        PeriodicTask("triage.low_priority", 6 * 3600, low_priority_suggestions),
        PeriodicTask("triage.urgency", 3600, urgency),
        PeriodicTask("gmail.schedule_incremental", settings.sync_interval_s, schedule_incremental),
        PeriodicTask("ml.classify_backlog", 300, classify_backlog),
        PeriodicTask("retention.cleanup", 3600, cleanup),
        PeriodicTask("notifications.reminders", 600, reminders),
        PeriodicTask("notifications.cleanup", 86_400, notifications.cleanup),
    ]
