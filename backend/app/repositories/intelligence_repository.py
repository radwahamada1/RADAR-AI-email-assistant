"""SQL for classification results, preferences, sender rules, insights, tasks and job
applications. Every request-path function takes ``user_id``."""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime, timedelta
from typing import Any

from sqlalchemy import and_, delete, func, or_, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    ClassificationFeedback,
    Email,
    EmailInsight,
    JobApplication,
    JobApplicationEvent,
    SenderRule,
    Task,
    UserPreferences,
)

# --- emails -------------------------------------------------------------------------------


async def update_email(session: AsyncSession, email_id: uuid.UUID, **values: Any) -> None:
    # No ORM synchronisation: avoids expiring in-memory objects (which would trigger implicit
    # lazy loads, unsupported in async). Callers keep their own copies of values they re-read.
    await session.execute(
        update(Email)
        .where(Email.id == email_id)
        .values(**values)
        .execution_options(synchronize_session=False)
    )


async def email_by_id(session: AsyncSession, email_id: uuid.UUID) -> Email | None:
    return await session.get(Email, email_id)


async def unclassified_email_ids(session: AsyncSession, limit: int) -> list[uuid.UUID]:
    rows = await session.execute(
        select(Email.id)
        .where(Email.classifier_version.is_(None), Email.insight_state.in_(["none", "skipped"]))
        .order_by(Email.internal_date.desc())
        .limit(limit)
    )
    return list(rows.scalars())


# --- preferences & sender rules -----------------------------------------------------------


async def get_preferences(session: AsyncSession, user_id: uuid.UUID) -> UserPreferences:
    prefs = await session.get(UserPreferences, user_id)
    if prefs is None:
        await session.execute(
            insert(UserPreferences).values(user_id=user_id).on_conflict_do_nothing()
        )
        prefs = await session.get(UserPreferences, user_id)
    assert prefs is not None
    return prefs


async def update_preferences(
    session: AsyncSession, user_id: uuid.UUID, **values: Any
) -> UserPreferences:
    await get_preferences(session, user_id)
    if values:
        await session.execute(
            update(UserPreferences).where(UserPreferences.user_id == user_id).values(**values)
        )
    prefs = await session.get(UserPreferences, user_id, populate_existing=True)
    assert prefs is not None
    return prefs


async def sender_rule_for(
    session: AsyncSession, user_id: uuid.UUID, address: str | None
) -> str | None:
    if not address or "@" not in address:
        return None
    domain = "@" + address.split("@", 1)[1].lower()
    rows = (
        await session.execute(
            select(SenderRule.pattern, SenderRule.effect).where(
                SenderRule.user_id == user_id, SenderRule.pattern.in_([address.lower(), domain])
            )
        )
    ).all()
    exact = [effect for pattern, effect in rows if "@" in pattern and not pattern.startswith("@")]
    return exact[0] if exact else (rows[0][1] if rows else None)


async def list_sender_rules(session: AsyncSession, user_id: uuid.UUID) -> list[SenderRule]:
    rows = await session.execute(
        select(SenderRule).where(SenderRule.user_id == user_id).order_by(SenderRule.pattern)
    )
    return list(rows.scalars())


async def upsert_sender_rule(
    session: AsyncSession, user_id: uuid.UUID, pattern: str, effect: str
) -> SenderRule:
    stmt = (
        insert(SenderRule)
        .values(user_id=user_id, pattern=pattern.lower(), effect=effect)
        .on_conflict_do_update(
            index_elements=[SenderRule.user_id, SenderRule.pattern], set_={"effect": effect}
        )
        .returning(SenderRule)
    )
    return (await session.execute(stmt)).scalar_one()


async def delete_sender_rule(session: AsyncSession, user_id: uuid.UUID, rule_id: uuid.UUID) -> bool:
    result = await session.execute(
        delete(SenderRule).where(SenderRule.id == rule_id, SenderRule.user_id == user_id)
    )
    return bool(getattr(result, "rowcount", 0))


async def add_feedback(session: AsyncSession, **values: Any) -> None:
    session.add(ClassificationFeedback(**values))


# --- insights -----------------------------------------------------------------------------


async def insight_for_email(
    session: AsyncSession, user_id: uuid.UUID, email_id: uuid.UUID
) -> EmailInsight | None:
    return (
        await session.execute(
            select(EmailInsight).where(
                EmailInsight.email_id == email_id, EmailInsight.user_id == user_id
            )
        )
    ).scalar_one_or_none()


async def save_insight(session: AsyncSession, **values: Any) -> None:
    stmt = insert(EmailInsight).values(**values)
    update_cols = {k: stmt.excluded[k] for k in values if k not in ("email_id", "user_id")}
    await session.execute(
        stmt.on_conflict_do_update(index_elements=[EmailInsight.email_id], set_=update_cols)
    )


async def insights_today(session: AsyncSession, user_id: uuid.UUID) -> int:
    since = datetime.now(UTC) - timedelta(days=1)
    return int(
        (
            await session.execute(
                select(func.count()).where(
                    EmailInsight.user_id == user_id, EmailInsight.created_at >= since
                )
            )
        ).scalar_one()
    )


async def summaries_for(
    session: AsyncSession, email_ids: list[uuid.UUID]
) -> dict[uuid.UUID, EmailInsight]:
    if not email_ids:
        return {}
    rows = await session.execute(select(EmailInsight).where(EmailInsight.email_id.in_(email_ids)))
    return {i.email_id: i for i in rows.scalars()}


# --- tasks --------------------------------------------------------------------------------


async def upsert_task(session: AsyncSession, **values: Any) -> None:
    """Insert unless a task with the same dedup key exists (user edits are never overwritten)."""
    await session.execute(
        insert(Task)
        .values(**values)
        .on_conflict_do_nothing(index_elements=[Task.user_id, Task.dedup_key])
    )


async def list_tasks(
    session: AsyncSession, user_id: uuid.UUID, *, include_closed: bool = False
) -> list[Task]:
    stmt = select(Task).where(Task.user_id == user_id)
    if not include_closed:
        stmt = stmt.where(Task.status.in_(["suggested", "confirmed"]))
    stmt = stmt.order_by(Task.due_at.asc().nulls_last(), Task.created_at.desc())
    return list((await session.execute(stmt)).scalars())


async def get_task(session: AsyncSession, user_id: uuid.UUID, task_id: uuid.UUID) -> Task | None:
    return (
        await session.execute(select(Task).where(Task.id == task_id, Task.user_id == user_id))
    ).scalar_one_or_none()


async def tasks_for_email(
    session: AsyncSession, user_id: uuid.UUID, email_id: uuid.UUID
) -> list[Task]:
    rows = await session.execute(
        select(Task)
        .where(Task.user_id == user_id, Task.source_email_id == email_id)
        .order_by(Task.created_at)
    )
    return list(rows.scalars())


async def due_tasks_between(session: AsyncSession, start: datetime, end: datetime) -> list[Task]:
    """System use (reminders): open tasks with an exact or date deadline in [start, end)."""
    rows = await session.execute(
        select(Task).where(
            Task.status.in_(["suggested", "confirmed"]),
            Task.due_precision.in_(["datetime", "date"]),
            and_(Task.due_at >= start, Task.due_at < end),
        )
    )
    return list(rows.scalars())


# --- job applications ---------------------------------------------------------------------


async def find_job_application(
    session: AsyncSession, user_id: uuid.UUID, company_key: str, match_key: str
) -> JobApplication | None:
    exact = (
        await session.execute(
            select(JobApplication).where(
                JobApplication.user_id == user_id, JobApplication.match_key == match_key
            )
        )
    ).scalar_one_or_none()
    if exact:
        return exact
    # Same company, one side without a position: treat as the same hiring process.
    rows = await session.execute(
        select(JobApplication)
        .where(
            JobApplication.user_id == user_id,
            or_(
                JobApplication.match_key == f"{company_key}|",
                JobApplication.match_key.like(f"{company_key}|%"),
            ),
        )
        .order_by(JobApplication.last_activity_at.desc().nulls_last())
    )
    candidates = list(rows.scalars())
    if match_key.endswith("|"):
        return candidates[0] if candidates else None
    return next((c for c in candidates if c.match_key.endswith("|")), None)


async def add_job_event(session: AsyncSession, **values: Any) -> None:
    await session.execute(
        insert(JobApplicationEvent)
        .values(**values)
        .on_conflict_do_nothing(
            index_elements=[
                JobApplicationEvent.job_application_id,
                JobApplicationEvent.source_email_id,
                JobApplicationEvent.stage,
            ]
        )
    )


async def list_job_applications(session: AsyncSession, user_id: uuid.UUID) -> list[JobApplication]:
    rows = await session.execute(
        select(JobApplication)
        .where(JobApplication.user_id == user_id)
        .order_by(JobApplication.last_activity_at.desc().nulls_last())
    )
    return list(rows.scalars())


async def get_job_application(
    session: AsyncSession, user_id: uuid.UUID, app_id: uuid.UUID
) -> JobApplication | None:
    return (
        await session.execute(
            select(JobApplication).where(
                JobApplication.id == app_id, JobApplication.user_id == user_id
            )
        )
    ).scalar_one_or_none()


async def job_events(
    session: AsyncSession, user_id: uuid.UUID, app_id: uuid.UUID
) -> list[JobApplicationEvent]:
    rows = await session.execute(
        select(JobApplicationEvent)
        .where(
            JobApplicationEvent.user_id == user_id, JobApplicationEvent.job_application_id == app_id
        )
        .order_by(JobApplicationEvent.occurred_at)
    )
    return list(rows.scalars())


def today() -> date:
    return datetime.now(UTC).date()
