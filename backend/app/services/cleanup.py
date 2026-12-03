"""Optional automatic cleanup (opt-in, off by default).

Moves old Promotions / Social / Updates / Forums mail (Gmail's own categories) to Gmail's Trash,
where it stays recoverable (~30 days) and every run can be undone from RADAR.

Never touched ("protected"): starred or important mail, high/critical priority, urgent or
action-required mail, and anything linked to a task, calendar entry or AI insight with facts —
i.e. deadlines, events and important information.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError, NotFoundError
from app.models import CalendarEntry, CleanupRun, ConnectedAccount, Email, EmailInsight, Task
from app.repositories import account_repository as accounts
from app.repositories import audit_repository as audit
from app.repositories import intelligence_repository as intel
from app.repositories.email_repository import GMAIL_CATEGORIES
from app.services.automation import Automation
from app.services.google_access import GoogleAccess
from app.services.inbox import InboxPermissionError, InboxService, can_manage

CLEANUP_JOB = "cleanup.run"
MAX_PER_RUN = 500
PROTECTED_LABELS = ["STARRED", "IMPORTANT"]


@dataclass
class Candidate:
    email: Email
    category: str


@dataclass
class Preview:
    candidates: list[Candidate]
    protected: int
    total_in_categories: int


def _gmail_labels(categories: list[str]) -> list[str]:
    return [GMAIL_CATEGORIES[c] for c in categories if c in GMAIL_CATEGORIES and c != "primary"]


class CleanupService:
    def __init__(self, session: AsyncSession, access: GoogleAccess | None) -> None:
        self.session = session
        self.access = access

    async def preview(
        self,
        user_id: uuid.UUID,
        account_id: uuid.UUID,
        *,
        categories: list[str],
        older_than_days: int,
        now: datetime | None = None,
        limit: int = MAX_PER_RUN,
    ) -> Preview:
        now = now or datetime.now(UTC)
        labels = _gmail_labels(categories)
        if not labels:
            return Preview([], 0, 0)
        base = [
            Email.user_id == user_id,
            Email.connected_account_id == account_id,
            Email.gmail_label_ids.overlap(labels),
            Email.internal_date < now - timedelta(days=older_than_days),
            ~Email.gmail_label_ids.overlap(["TRASH", "SPAM", "DRAFT"]),
        ]
        linked_task = select(Task.source_email_id).where(
            Task.user_id == user_id, Task.source_email_id.is_not(None), Task.status != "dismissed"
        )
        linked_event = select(CalendarEntry.source_email_id).where(
            CalendarEntry.user_id == user_id,
            CalendarEntry.source_email_id.is_not(None),
            CalendarEntry.status != "dismissed",
        )
        informative = select(EmailInsight.email_id).where(
            EmailInsight.user_id == user_id,
            (EmailInsight.action_required.is_(True))
            | (func.jsonb_array_length(EmailInsight.facts) > 0),
        )
        safe = [
            ~Email.gmail_label_ids.overlap(PROTECTED_LABELS),
            func.coalesce(Email.priority_level, "low").not_in(["critical", "high"]),
            Email.urgent.is_(False),
            Email.action_required.is_(False),
            Email.id.not_in(linked_task),
            Email.id.not_in(linked_event),
            Email.id.not_in(informative),
        ]
        total = (await self.session.execute(select(func.count()).where(*base))).scalar_one()
        rows = (
            await self.session.execute(
                select(Email).where(*base, *safe).order_by(Email.internal_date).limit(limit)
            )
        ).scalars()
        reverse = {v: k for k, v in GMAIL_CATEGORIES.items()}
        candidates = [
            Candidate(e, next((reverse[x] for x in e.gmail_label_ids if x in reverse), "other"))
            for e in rows
        ]
        eligible = (
            await self.session.execute(select(func.count()).where(*base, *safe))
        ).scalar_one()
        return Preview(candidates, int(total) - int(eligible), int(total))

    async def run(
        self, user_id: uuid.UUID, account: ConnectedAccount, *, trigger: str
    ) -> CleanupRun:
        prefs = await intel.get_preferences(self.session, user_id)
        if trigger == "scheduled" and not prefs.cleanup_enabled:
            raise AppError("Cleanup is turned off")
        if not can_manage(account):
            raise InboxPermissionError()
        preview = await self.preview(
            user_id,
            account.id,
            categories=list(prefs.cleanup_categories),
            older_than_days=prefs.cleanup_older_than_days,
        )
        run = CleanupRun(
            user_id=user_id,
            connected_account_id=account.id,
            trigger=trigger,
            status="running",
            categories=list(prefs.cleanup_categories),
            older_than_days=prefs.cleanup_older_than_days,
            candidates=len(preview.candidates),
            protected=preview.protected,
        )
        self.session.add(run)
        await self.session.flush()
        try:
            result = await InboxService(self.session, self.access).apply(
                user_id, [c.email.id for c in preview.candidates], "trash", actor="system"
            )
        except InboxPermissionError:
            run.status, run.error, run.finished_at = (
                "failed",
                "missing_permission",
                datetime.now(UTC),
            )
            raise
        run.trashed = result.applied
        run.message_ids = result.gmail_ids
        run.status = "completed" if result.failed == 0 or result.applied else "failed"
        run.error = f"{result.failed} could not be moved" if result.failed else None
        run.finished_at = datetime.now(UTC)
        prefs.cleanup_last_run_at = run.finished_at
        if run.trashed:
            await Automation(self.session).notify(
                user_id,
                category="cleanup",
                kind="cleanup_done",
                title="Inbox cleanup finished",
                body=f"Moved {run.trashed} old emails to Gmail's Trash. "
                "You can undo this in Settings → Cleanup.",
                ref_type="cleanup_run",
                ref_id=str(run.id),
                dedup_key=f"cleanup:{run.id}",
                prefs=prefs,
            )
        await audit.record(
            self.session,
            user_id=user_id,
            actor="system" if trigger == "scheduled" else "user",
            event_type="cleanup.completed",
            target_type="cleanup_run",
            target_id=str(run.id),
            details={"trashed": run.trashed, "protected": run.protected, "trigger": trigger},
        )
        return run

    async def undo(self, user_id: uuid.UUID, run_id: uuid.UUID) -> CleanupRun:
        run = (
            await self.session.execute(
                select(CleanupRun)
                .where(CleanupRun.id == run_id, CleanupRun.user_id == user_id)
                .with_for_update()
            )
        ).scalar_one_or_none()
        if run is None:
            raise NotFoundError("Cleanup run not found")
        if run.status != "completed" or not run.message_ids:
            raise AppError("This cleanup cannot be undone")
        if datetime.now(UTC) - (run.finished_at or run.started_at) > timedelta(days=29):
            raise AppError("Gmail empties Trash after 30 days; this run can no longer be undone")
        account = await accounts.get_for_user(self.session, user_id, run.connected_account_id)
        if account is None or not can_manage(account):
            raise InboxPermissionError()
        await InboxService(self.session, self.access).untrash_gmail_ids(
            user_id, account.id, list(run.message_ids)
        )
        run.status, run.undone_at = "undone", datetime.now(UTC)
        await audit.record(
            self.session,
            user_id=user_id,
            actor="user",
            event_type="cleanup.undone",
            target_type="cleanup_run",
            target_id=str(run.id),
            details={"restored": len(run.message_ids)},
        )
        return run

    async def history(self, user_id: uuid.UUID, limit: int = 20) -> list[CleanupRun]:
        rows = await self.session.execute(
            select(CleanupRun)
            .where(CleanupRun.user_id == user_id)
            .order_by(CleanupRun.started_at.desc())
            .limit(limit)
        )
        return list(rows.scalars())


async def due_accounts(
    session: AsyncSession, now: datetime | None = None
) -> list[tuple[uuid.UUID, uuid.UUID]]:
    """(user_id, account_id) pairs whose weekly (or configured) cleanup is due."""
    from app.models import UserPreferences

    now = now or datetime.now(UTC)
    rows = await session.execute(
        select(
            UserPreferences.user_id,
            ConnectedAccount.id,
            UserPreferences.cleanup_last_run_at,
            UserPreferences.cleanup_interval_days,
            ConnectedAccount.granted_scopes,
        )
        .join(ConnectedAccount, ConnectedAccount.user_id == UserPreferences.user_id)
        .where(UserPreferences.cleanup_enabled.is_(True), ConnectedAccount.status == "active")
    )
    due = []
    from app.integrations.google_oauth.client import GMAIL_MODIFY

    for user_id, account_id, last, interval, scopes in rows:
        if GMAIL_MODIFY not in (scopes or []):
            continue
        if last is None or now - last >= timedelta(days=int(interval)):
            due.append((user_id, account_id))
    return due
