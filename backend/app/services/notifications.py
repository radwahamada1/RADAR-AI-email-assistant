"""Reminder notifications (docs/ARCHITECTURE.md §Notifications).

A periodic task turns upcoming deadlines and interviews into rows in ``notifications`` (deduped
per item and day). The extension polls ``GET /notifications`` with chrome.alarms, shows them with
chrome.notifications and acknowledges them. Notification text never contains email bodies.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import CalendarEntry, JobApplication, Notification, Task, UserPreferences

LOOKAHEAD = timedelta(hours=24)


def _when(dt: datetime, now: datetime) -> str:
    hours = (dt - now).total_seconds() / 3600
    if hours <= 1:
        return "within the hour"
    if hours < 24:
        return f"in about {round(hours)} hours"
    return f"on {dt:%a %d %b}"


async def _opted_out(session: AsyncSession) -> set[uuid.UUID]:
    rows = await session.execute(
        select(UserPreferences.user_id).where(UserPreferences.notifications_enabled.is_(False))
    )
    return set(rows.scalars())


async def generate_reminders(session: AsyncSession, now: datetime | None = None) -> int:
    now = now or datetime.now(UTC)
    opted_out = await _opted_out(session)
    values: list[dict[str, object]] = []
    tasks = await session.execute(
        select(Task).where(
            Task.status.in_(["suggested", "confirmed"]),
            Task.due_precision.in_(["datetime", "date"]),
            Task.due_at >= now - timedelta(hours=1),
            Task.due_at < now + LOOKAHEAD,
        )
    )
    for t in tasks.scalars():
        if t.user_id in opted_out or t.due_at is None:
            continue
        values.append(
            {
                "user_id": t.user_id,
                "kind": "task_due",
                "title": "Deadline coming up",
                "body": f"{t.title[:120]} is due {_when(t.due_at, now)}.",
                "ref_type": "task",
                "ref_id": str(t.id),
                "dedup_key": f"task_due:{t.id}:{t.due_at:%Y-%m-%d}",
            }
        )
    interviews = await session.execute(
        select(JobApplication).where(
            JobApplication.status == "interviewing",
            JobApplication.next_interview_at >= now,
            JobApplication.next_interview_at < now + LOOKAHEAD,
        )
    )
    for j in interviews.scalars():
        if j.user_id in opted_out or j.next_interview_at is None:
            continue
        values.append(
            {
                "user_id": j.user_id,
                "kind": "interview",
                "title": f"Interview with {j.company[:80]}",
                "body": f"Your interview is {_when(j.next_interview_at, now)}.",
                "ref_type": "job_application",
                "ref_id": str(j.id),
                "dedup_key": f"interview:{j.id}:{j.next_interview_at:%Y-%m-%dT%H}",
            }
        )
    # Suggested reminder dates on tasks (set by automation or edited by the user).
    reminders = await session.execute(
        select(Task).where(
            Task.status.in_(["suggested", "confirmed"]),
            Task.remind_at.is_not(None),
            Task.remind_at <= now,
            Task.remind_at >= now - timedelta(hours=6),
        )
    )
    for t in reminders.scalars():
        if t.user_id in opted_out:
            continue
        due = f" — due {_when(t.due_at, now)}" if t.due_at and t.due_at > now else ""
        values.append(
            {
                "user_id": t.user_id,
                "category": "reminder",
                "kind": "task_reminder",
                "title": "Reminder",
                "body": f"{t.title[:150]}{due}.",
                "ref_type": "task",
                "ref_id": str(t.id),
                "dedup_key": f"task_reminder:{t.id}:{t.remind_at:%Y-%m-%dT%H}",
            }
        )
    # Calendar entries starting within the next 24 hours.
    events = await session.execute(
        select(CalendarEntry).where(
            CalendarEntry.status == "confirmed",
            CalendarEntry.starts_at >= now,
            CalendarEntry.starts_at < now + LOOKAHEAD,
        )
    )
    for c in events.scalars():
        if c.user_id in opted_out:
            continue
        values.append(
            {
                "user_id": c.user_id,
                "category": "event",
                "kind": "event_soon",
                "title": "Coming up",
                "body": f"{c.title[:150]} starts {_when(c.starts_at, now)}.",
                "ref_type": "calendar_entry",
                "ref_id": str(c.id),
                "dedup_key": f"event_soon:{c.id}:{c.starts_at:%Y-%m-%d}",
            }
        )
    if not values:
        return 0
    for v in values:
        v.setdefault("category", "reminder")
    result = await session.execute(
        insert(Notification)
        .values(values)
        .on_conflict_do_nothing(index_elements=[Notification.user_id, Notification.dedup_key])
        .returning(Notification.id)
    )
    return len(result.all())


async def pending_for(session: AsyncSession, user_id: uuid.UUID) -> list[Notification]:
    """Undelivered notifications for desktop popups (empty when the user turned popups off;
    they still appear in the Notification Center)."""
    prefs = await session.get(UserPreferences, user_id)
    if prefs is not None and not prefs.desktop_notifications:
        await session.execute(
            update(Notification)
            .where(Notification.user_id == user_id, Notification.delivered_at.is_(None))
            .values(delivered_at=datetime.now(UTC))
        )
        return []
    rows = await session.execute(
        select(Notification)
        .where(
            Notification.user_id == user_id,
            Notification.delivered_at.is_(None),
            Notification.dismissed_at.is_(None),
        )
        .order_by(Notification.created_at)
        .limit(20)
    )
    return list(rows.scalars())


# --- Notification Center ------------------------------------------------------------------


def _open(user_id: uuid.UUID) -> list[object]:
    return [Notification.user_id == user_id, Notification.dismissed_at.is_(None)]


async def center(
    session: AsyncSession, user_id: uuid.UUID, *, unread_only: bool = False, limit: int = 50
) -> list[Notification]:
    stmt = select(Notification).where(*_open(user_id))  # type: ignore[arg-type]
    if unread_only:
        stmt = stmt.where(Notification.read_at.is_(None))
    rows = await session.execute(stmt.order_by(Notification.created_at.desc()).limit(limit))
    return list(rows.scalars())


async def unread_count(session: AsyncSession, user_id: uuid.UUID) -> int:
    """The toolbar badge: unread, not dismissed RADAR notifications (not Gmail's unread mail)."""
    return int(
        (
            await session.execute(
                select(func.count()).where(
                    *_open(user_id),  # type: ignore[arg-type]
                    Notification.read_at.is_(None),
                )
            )
        ).scalar_one()
    )


async def mark_read(
    session: AsyncSession, user_id: uuid.UUID, ids: list[uuid.UUID] | None, *, unread: bool = False
) -> int:
    stmt = update(Notification).where(Notification.user_id == user_id)
    if ids is not None:
        stmt = stmt.where(Notification.id.in_(ids))
    now = datetime.now(UTC)
    if unread:
        stmt = stmt.where(Notification.read_at.is_not(None)).values(read_at=None)
    else:
        # Reading in the panel also counts as delivered: no late desktop popup afterwards.
        stmt = stmt.where(Notification.read_at.is_(None)).values(
            read_at=now, delivered_at=func.coalesce(Notification.delivered_at, now)
        )
    result = await session.execute(stmt.returning(Notification.id))
    return len(result.all())


async def dismiss(session: AsyncSession, user_id: uuid.UUID, ids: list[uuid.UUID] | None) -> int:
    now = datetime.now(UTC)
    stmt = update(Notification).where(
        Notification.user_id == user_id, Notification.dismissed_at.is_(None)
    )
    if ids is not None:
        stmt = stmt.where(Notification.id.in_(ids))
    result = await session.execute(
        stmt.values(
            dismissed_at=now,
            read_at=func.coalesce(Notification.read_at, now),
            delivered_at=func.coalesce(Notification.delivered_at, now),
        ).returning(Notification.id)
    )
    return len(result.all())


async def mark_delivered(session: AsyncSession, user_id: uuid.UUID, ids: list[uuid.UUID]) -> int:
    if not ids:
        return 0
    result = await session.execute(
        update(Notification)
        .where(
            Notification.user_id == user_id,
            Notification.id.in_(ids),
            Notification.delivered_at.is_(None),
        )
        .values(delivered_at=datetime.now(UTC))
        .returning(Notification.id)
    )
    return len(result.all())


async def cleanup(session: AsyncSession, older_than_days: int = 30) -> None:
    from sqlalchemy import delete

    await session.execute(
        delete(Notification).where(
            Notification.created_at < datetime.now(UTC) - timedelta(days=older_than_days)
        )
    )
