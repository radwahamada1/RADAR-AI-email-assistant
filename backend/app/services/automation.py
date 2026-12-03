"""Turns extracted items (rules or LLM) into tasks, calendar entries and notifications.

One place decides, from the user's preferences:
- whether an item is confirmed automatically (confident, exact date, important email) or kept as
  ``suggested`` — the state in which RADAR asks the user to confirm;
- the task's priority (email importance and deadline proximity) and suggested reminder date;
- whether a new item produces a notification (recent emails only, so a backfill of old mail
  does not flood the Notification Center).

Dedup: deadline/event keys are cross-email (title + date), so a deadline repeated in reminder
emails or replies in a thread maps to one item. Existing items are never overwritten.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, time, timedelta

from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import CalendarEntry, Email, Notification, Task, UserPreferences
from app.services.rule_extraction import RuleEvent, RuleTask, dedup_key

LEVEL_RANK = {"low": 0, "medium": 1, "high": 2, "critical": 3}
RANK_LEVEL = {v: k for k, v in LEVEL_RANK.items()}
NOTIFY_WINDOW = timedelta(days=2)
EXPIRED = timedelta(days=1)  # rule deadlines older than this are not turned into tasks
EXACT = ("date", "datetime")


def is_important(email: Email, prefs: UserPreferences) -> bool:
    """Importance (who/what the email is) — separate from whether it asks for action."""
    level = LEVEL_RANK.get(email.priority_level or "low", 0)
    flagged = bool({"IMPORTANT", "STARRED"} & set(email.gmail_label_ids or []))
    return flagged or level >= LEVEL_RANK.get(prefs.important_min_priority, 2)


def task_priority(email_level: str | None, due_at: datetime | None, now: datetime) -> str:
    rank = LEVEL_RANK.get(email_level or "medium", 1)
    if due_at is not None:
        hours = (due_at - now).total_seconds() / 3600
        proximity = 3 if hours <= 24 else 2 if hours <= 72 else 1 if hours <= 168 else 0
        rank = max(rank, proximity)
    return RANK_LEVEL[max(1, rank)]  # an actionable task is never "low"


def suggested_reminder(due_at: datetime | None, precision: str, now: datetime) -> datetime | None:
    """Two days ahead for distant deadlines, the morning before for near ones, two hours before
    for same-day ones. None when there is no reliable date or the moment has passed."""
    if due_at is None or precision not in (*EXACT, "week"):
        return None
    lead = due_at - now
    if lead <= timedelta(hours=2):
        return None
    if lead <= timedelta(hours=24):
        return due_at - timedelta(hours=2)
    days = 2 if lead > timedelta(days=3) else 1
    remind = datetime.combine((due_at - timedelta(days=days)).date(), time(9, 0), tzinfo=UTC)
    return remind if remind > now else due_at - timedelta(hours=2)


@dataclass
class Saved:
    tasks: int = 0
    events: int = 0


class Automation:
    def __init__(
        self, session: AsyncSession, now: datetime | None = None, *, notify_new: bool = True
    ) -> None:
        self.session = session
        self.now = now or datetime.now(UTC)
        # False while re-processing mail the user already has (backfill): items are created,
        # but no "new task / event / important email" notification is raised for them.
        self.notify_new = notify_new

    # --- tasks ------------------------------------------------------------------------------

    async def save_task(
        self,
        email: Email,
        prefs: UserPreferences,
        *,
        title: str,
        description: str | None,
        category: str,
        due_at: datetime | None,
        due_precision: str,
        due_text: str | None,
        confidence: float,
        evidence: str,
        origin: str,
    ) -> Task | None:
        """Insert a task unless an equivalent one exists. Returns the new task, or None."""
        confident = confidence >= prefs.auto_confirm_confidence and due_precision in EXACT
        status = "confirmed" if confident and is_important(email, prefs) else "suggested"
        values = {
            "user_id": email.user_id,
            "source_email_id": email.id,
            "title": title[:200],
            "description": description,
            "origin": origin,
            "status": status,
            "priority": task_priority(email.priority_level, due_at, self.now),
            "due_at": due_at,
            "due_precision": due_precision,
            "due_text": due_text,
            "confidence": max(0.0, min(1.0, confidence)),
            "evidence": evidence[:300],
            "category": category,
            "remind_at": suggested_reminder(due_at, due_precision, self.now),
            "dedup_key": dedup_key(
                "t", title, due_at if due_precision in EXACT else None, str(email.id)
            ),
        }
        row = (
            await self.session.execute(
                insert(Task)
                .values(**values)
                .on_conflict_do_nothing(index_elements=[Task.user_id, Task.dedup_key])
                .returning(Task.id)
            )
        ).scalar_one_or_none()
        if row is None:
            return None
        task = await self.session.get(Task, row)
        if task and prefs.notify_new_tasks and self._recent(email):
            await self.notify(
                email.user_id,
                category="task",
                kind="task_new" if status == "confirmed" else "task_confirm",
                title="New task" if status == "confirmed" else "Confirm a detected task",
                body=f"{task.title[:150]}" + (f" — due {due_text}" if due_text else ""),
                ref_type="task",
                ref_id=str(task.id),
                dedup_key=f"task_new:{task.id}",
                prefs=prefs,
            )
        return task

    async def save_rule_tasks(
        self, email: Email, prefs: UserPreferences, tasks: list[RuleTask]
    ) -> int:
        if not prefs.auto_extract_tasks:
            return 0
        created = 0
        for t in tasks:
            if t.due_at is not None and t.due_precision in EXACT and t.due_at < self.now - EXPIRED:
                continue  # an old email's deadline that already passed is not a task any more
            if await self.save_task(
                email,
                prefs,
                title=t.title,
                description=t.description,
                category=t.category,
                due_at=t.due_at,
                due_precision=t.due_precision,
                due_text=t.due_text,
                confidence=t.confidence,
                evidence=t.evidence,
                origin="rules",
            ):
                created += 1
        return created

    # --- calendar ---------------------------------------------------------------------------

    async def save_event(
        self, email: Email, prefs: UserPreferences, event: RuleEvent, *, origin: str = "rules"
    ) -> CalendarEntry | None:
        if not prefs.auto_extract_events:
            return None
        if (event.ends_at or event.starts_at) < self.now - EXPIRED:
            return None  # an event from old mail that is already over: nothing to confirm
        confirmed = (
            prefs.calendar_auto_add
            and event.confidence >= prefs.auto_confirm_confidence - 0.05
            and not event.all_day
        )
        values = {
            "user_id": email.user_id,
            "source_email_id": email.id,
            "title": event.title[:200],
            "kind": event.kind,
            "starts_at": event.starts_at,
            "ends_at": event.ends_at,
            "all_day": event.all_day,
            "location": event.location,
            "status": "confirmed" if confirmed else "suggested",
            "origin": origin,
            "confidence": event.confidence,
            "evidence": event.evidence[:300],
            "dedup_key": dedup_key("e", event.title, event.starts_at, str(email.id)),
        }
        row = (
            await self.session.execute(
                insert(CalendarEntry)
                .values(**values)
                .on_conflict_do_nothing(
                    index_elements=[CalendarEntry.user_id, CalendarEntry.dedup_key]
                )
                .returning(CalendarEntry.id)
            )
        ).scalar_one_or_none()
        if row is None:
            return None
        entry = await self.session.get(CalendarEntry, row)
        if entry and prefs.notify_new_events and self._recent(email) and entry.starts_at > self.now:
            when = entry.starts_at.strftime("%a %d %b") + (
                "" if entry.all_day else entry.starts_at.strftime(" %H:%M UTC")
            )
            await self.notify(
                email.user_id,
                category="event",
                kind="event_new" if confirmed else "event_confirm",
                title="Added to your calendar" if confirmed else "Confirm a detected event",
                body=f"{entry.title[:150]} — {when}",
                ref_type="calendar_entry",
                ref_id=str(entry.id),
                dedup_key=f"event_new:{entry.id}",
                prefs=prefs,
            )
        return entry

    # --- superseding rule items when the LLM analyses the email ------------------------------

    async def supersede_rule_tasks(self, email_id: uuid.UUID) -> int:
        """The LLM's grounded tasks replace the rules' guesses the user has not touched."""
        result = await self.session.execute(
            delete(Task).where(
                Task.source_email_id == email_id,
                Task.origin == "rules",
                Task.status == "suggested",
                Task.user_edited.is_(False),
            )
        )
        return int(result.rowcount or 0)  # type: ignore[attr-defined]

    # --- notifications ----------------------------------------------------------------------

    def _recent(self, email: Email) -> bool:
        return self.notify_new and email.internal_date >= self.now - NOTIFY_WINDOW

    async def notify(
        self,
        user_id: uuid.UUID,
        *,
        category: str,
        kind: str,
        title: str,
        body: str,
        ref_type: str | None,
        ref_id: str | None,
        dedup_key: str,
        prefs: UserPreferences,
    ) -> bool:
        if not prefs.notifications_enabled:
            return False
        result = await self.session.execute(
            insert(Notification)
            .values(
                user_id=user_id,
                category=category,
                kind=kind,
                title=title[:200],
                body=body[:500],
                ref_type=ref_type,
                ref_id=ref_id,
                dedup_key=dedup_key[:200],
                # Desktop popups are shown for undelivered rows; opting out marks them delivered.
                delivered_at=None if prefs.desktop_notifications else self.now,
            )
            .on_conflict_do_nothing(index_elements=[Notification.user_id, Notification.dedup_key])
            .returning(Notification.id)
        )
        return result.scalar_one_or_none() is not None

    async def notify_important_email(self, email: Email, prefs: UserPreferences) -> bool:
        if not (prefs.notify_important_email and email.is_unread and self._recent(email)):
            return False
        if not is_important(email, prefs):
            return False
        sender = email.from_name or email.from_address or "someone"
        return await self.notify(
            email.user_id,
            category="email",
            kind="important_email",
            title=f"Important email from {sender[:60]}",
            body=(email.subject or "(no subject)")[:200],
            ref_type="email",
            ref_id=str(email.id),
            dedup_key=f"important_email:{email.id}",
            prefs=prefs,
        )

    async def open_deadline(self, email_id: uuid.UUID) -> datetime | None:
        """Earliest open, dated task deadline linked to the email (drives urgency/priority)."""
        return (
            await self.session.execute(
                select(Task.due_at)
                .where(
                    Task.source_email_id == email_id,
                    Task.status.in_(["suggested", "confirmed"]),
                    Task.due_precision.in_(["datetime", "date", "week"]),
                    Task.due_at.is_not(None),
                )
                .order_by(Task.due_at)
                .limit(1)
            )
        ).scalar_one_or_none()
