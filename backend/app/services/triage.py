"""Importance-based workflow (docs/UPGRADE_PLAN.md §5).

Importance and action are separate signals on every email:
- ``priority_level`` (+ Gmail IMPORTANT/STARRED) says how much the email matters;
- ``action_required`` / ``urgent`` say whether it asks the user to do something, and how soon.

Workflow:
- high: tasks/events are extracted and the user is notified (``automation``);
- medium: organized by category, surfaced in lists, no interruption;
- low: RADAR never acts on its own. A periodic pass proposes archiving a batch of old
  low-priority inbox mail as one approval request (``ActionProposal``, exact-hash approval).
  The user approves, dismisses (reject) or ignores it (it expires). Nothing is ever deleted.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import ActionProposal, CalendarEntry, ConnectedAccount, Email, Task, UserPreferences
from app.services.actions import args_hash
from app.services.automation import Automation

MIN_BATCH = 10
MAX_BATCH = 200
MIN_AGE = timedelta(days=3)
WINDOW = timedelta(days=45)
SUGGESTION_TTL = timedelta(days=7)
URGENT_WINDOW = timedelta(hours=72)

_REFRESH_URGENCY = text(
    """
    UPDATE emails AS e SET urgent = sub.urgent, updated_at = now()
    FROM (
        SELECT e2.id,
               (coalesce(e2.priority_level, '') = 'critical' OR EXISTS (
                    SELECT 1 FROM tasks t
                    WHERE t.source_email_id = e2.id
                      AND t.status IN ('suggested', 'confirmed')
                      AND t.due_precision IN ('datetime', 'date', 'week')
                      AND t.due_at >= :now AND t.due_at <= :until
               )) AS urgent
        FROM emails e2
        WHERE e2.urgent
           OR e2.id IN (SELECT source_email_id FROM tasks WHERE source_email_id IS NOT NULL)
    ) AS sub
    WHERE e.id = sub.id AND e.urgent IS DISTINCT FROM sub.urgent
    """
)


async def refresh_urgency(session: AsyncSession, now: datetime | None = None) -> int:
    """Urgency depends on time: an email stops being urgent when its deadline passes (or the
    task is done) and becomes urgent when a deadline enters the 72-hour window."""
    now = now or datetime.now(UTC)
    result = await session.execute(_REFRESH_URGENCY, {"now": now, "until": now + URGENT_WINDOW})
    return int(getattr(result, "rowcount", 0) or 0)


def _still_low_priority(user_id: uuid.UUID) -> list[Any]:
    """What makes an email safe to suggest (and, at approval time, safe to act on): fully
    processed by the extractor, low priority, not starred/important, no action, no urgency,
    no task or calendar entry linked to it."""
    linked_tasks = select(Task.source_email_id).where(
        Task.user_id == user_id, Task.source_email_id.is_not(None)
    )
    linked_events = select(CalendarEntry.source_email_id).where(
        CalendarEntry.user_id == user_id, CalendarEntry.source_email_id.is_not(None)
    )
    return [
        Email.user_id == user_id,
        Email.rules_version.is_not(None),  # not before the extractor has looked at it
        Email.priority_level == "low",
        ~Email.gmail_label_ids.overlap(["STARRED", "IMPORTANT", "TRASH", "SPAM", "DRAFT"]),
        Email.action_required.is_(False),
        Email.urgent.is_(False),
        Email.id.not_in(linked_tasks),
        Email.id.not_in(linked_events),
    ]


async def low_priority_candidates(
    session: AsyncSession, user_id: uuid.UUID, account_id: uuid.UUID, now: datetime
) -> list[Email]:
    rows = await session.execute(
        select(Email)
        .where(
            *_still_low_priority(user_id),
            Email.connected_account_id == account_id,
            Email.gmail_label_ids.contains(["INBOX"]),
            Email.internal_date < now - MIN_AGE,
            Email.internal_date >= now - WINDOW,
        )
        .order_by(Email.internal_date)
        .limit(MAX_BATCH)
    )
    return list(rows.scalars())


async def still_eligible(
    session: AsyncSession, user_id: uuid.UUID, email_ids: list[uuid.UUID]
) -> list[uuid.UUID]:
    """Re-check a frozen suggestion at approval time. Mail can change in the meantime (starred,
    a deadline found, priority raised); such emails are skipped. This only ever shrinks the set
    the user approved, so the exact-hash guarantee still holds."""
    if not email_ids:
        return []
    rows = await session.execute(
        select(Email.id).where(*_still_low_priority(user_id), Email.id.in_(email_ids))
    )
    keep = set(rows.scalars())
    return [i for i in email_ids if i in keep]


async def _pending_suggestion(session: AsyncSession, user_id: uuid.UUID, now: datetime) -> bool:
    count = (
        await session.execute(
            select(func.count()).where(
                ActionProposal.user_id == user_id,
                ActionProposal.action_type == "archive_emails",
                ActionProposal.conversation_id.is_(None),
                ActionProposal.status == "pending",
                ActionProposal.expires_at > now,
            )
        )
    ).scalar_one()
    return bool(count)


async def suggest_low_priority(
    session: AsyncSession,
    user_id: uuid.UUID,
    account: ConnectedAccount,
    prefs: UserPreferences,
    now: datetime | None = None,
) -> ActionProposal | None:
    now = now or datetime.now(UTC)
    if not prefs.low_priority_suggestions or await _pending_suggestion(session, user_id, now):
        return None
    batch = await low_priority_candidates(session, user_id, account.id, now)
    if len(batch) < MIN_BATCH:
        return None
    args: dict[str, Any] = {
        "account_id": str(account.id),
        "email_ids": [str(e.id) for e in batch],
        "count": len(batch),
        "reason": "Low priority, no action or deadline, older than 3 days",
        # What the user sees and approves (sender + subject only, no content).
        "emails": [
            {"from": (e.from_name or e.from_address or "")[:80], "subject": (e.subject or "")[:120]}
            for e in batch[:25]
        ],
    }
    proposal = ActionProposal(
        user_id=user_id,
        conversation_id=None,
        action_type="archive_emails",
        frozen_args=args,
        args_hash=args_hash(args),
        summary=f"Archive {len(batch)} low-priority emails",
        consequences=[
            "Removes them from your Gmail Inbox. They stay in All Mail and can be moved back.",
            "Nothing is deleted. Starred, important and actionable emails are never included.",
        ],
        warnings=[],
        status="pending",
        expires_at=now + SUGGESTION_TTL,
    )
    session.add(proposal)
    await session.flush()
    if prefs.notify_suggestions:
        await Automation(session, now).notify(
            user_id,
            category="suggestion",
            kind="archive_suggestion",
            title="Inbox suggestion — needs your approval",
            body=f"{len(batch)} low-priority emails could be archived. "
            "Review before anything changes.",
            ref_type="action_proposal",
            ref_id=str(proposal.id),
            dedup_key=f"suggestion:{proposal.id}",
            prefs=prefs,
        )
    return proposal


async def run_for_all(session: AsyncSession, now: datetime | None = None) -> int:
    from app.repositories import intelligence_repository as intel

    created = 0
    accounts = await session.execute(
        select(ConnectedAccount).where(ConnectedAccount.status == "active")
    )
    for account in accounts.scalars():
        prefs = await intel.get_preferences(session, account.user_id)
        if await suggest_low_priority(session, account.user_id, account, prefs, now):
            created += 1
    return created
