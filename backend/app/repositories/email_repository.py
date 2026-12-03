"""SQL for email threads and emails. Request-path reads are always scoped by ``user_id``."""

from __future__ import annotations

import uuid
from collections.abc import Iterable
from datetime import datetime
from typing import Any

from sqlalchemy import and_, case, delete, func, or_, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.integrations.gmail.parser import ParsedMessage
from app.models import Email, EmailThread


async def existing_gmail_ids(
    session: AsyncSession, account_id: uuid.UUID, gmail_ids: Iterable[str]
) -> set[str]:
    ids = list(gmail_ids)
    if not ids:
        return set()
    rows = await session.execute(
        select(Email.gmail_message_id).where(
            Email.connected_account_id == account_id, Email.gmail_message_id.in_(ids)
        )
    )
    return set(rows.scalars())


async def upsert_message(
    session: AsyncSession, *, user_id: uuid.UUID, account_id: uuid.UUID, msg: ParsedMessage
) -> uuid.UUID:
    """Insert or update one message and its thread. Idempotent (unique per account+gmail id)."""
    thread_stmt = (
        insert(EmailThread)
        .values(
            user_id=user_id,
            connected_account_id=account_id,
            gmail_thread_id=msg.thread_id,
            subject=msg.subject,
            last_message_at=msg.internal_date,
        )
        .on_conflict_do_update(
            index_elements=[EmailThread.connected_account_id, EmailThread.gmail_thread_id],
            set_={
                "last_message_at": func.greatest(EmailThread.last_message_at, msg.internal_date),
                "updated_at": func.now(),
            },
        )
        .returning(EmailThread.id)
    )
    thread_id = (await session.execute(thread_stmt)).scalar_one()

    values = {
        "user_id": user_id,
        "connected_account_id": account_id,
        "thread_id": thread_id,
        "gmail_message_id": msg.gmail_id,
        "rfc822_message_id": msg.rfc822_message_id,
        "from_address": msg.sender.address if msg.sender else None,
        "from_name": msg.sender.name if msg.sender else None,
        "to_addresses": [a.as_dict() for a in msg.to],
        "cc_addresses": [a.as_dict() for a in msg.cc],
        "subject": msg.subject,
        "snippet": msg.snippet,
        "internal_date": msg.internal_date,
        "gmail_label_ids": msg.label_ids,
        "is_unread": msg.is_unread,
        "attachments": [a.as_dict() for a in msg.attachments],
        "list_headers": msg.list_headers,
        "size_estimate": msg.size_estimate,
        "body_sha256": msg.body_sha256,
    }
    email_stmt = (
        insert(Email)
        .values(**values)
        .on_conflict_do_update(
            index_elements=[Email.connected_account_id, Email.gmail_message_id],
            set_={
                "gmail_label_ids": msg.label_ids,
                "is_unread": msg.is_unread,
                "snippet": msg.snippet,
                "updated_at": func.now(),
                # Content changed (rare: Gmail messages are immutable) → reprocess later.
                "processing_state": case(
                    (Email.body_sha256.is_distinct_from(msg.body_sha256), "pending"),
                    else_=Email.processing_state,
                ),
                "body_sha256": msg.body_sha256,
            },
        )
        .returning(Email.id)
    )
    email_id: uuid.UUID = (await session.execute(email_stmt)).scalar_one()
    await _refresh_thread_count(session, thread_id)
    return email_id


async def _refresh_thread_count(session: AsyncSession, thread_id: uuid.UUID) -> None:
    count = select(func.count()).where(Email.thread_id == thread_id).scalar_subquery()
    await session.execute(
        update(EmailThread).where(EmailThread.id == thread_id).values(message_count=count)
    )


async def update_labels(
    session: AsyncSession, account_id: uuid.UUID, gmail_id: str, label_ids: list[str]
) -> None:
    await session.execute(
        update(Email)
        .where(Email.connected_account_id == account_id, Email.gmail_message_id == gmail_id)
        .values(gmail_label_ids=label_ids, is_unread="UNREAD" in label_ids, updated_at=func.now())
    )


async def delete_messages(
    session: AsyncSession, account_id: uuid.UUID, gmail_ids: Iterable[str]
) -> int:
    ids = list(gmail_ids)
    if not ids:
        return 0
    thread_ids = (
        await session.execute(
            delete(Email)
            .where(Email.connected_account_id == account_id, Email.gmail_message_id.in_(ids))
            .returning(Email.thread_id)
        )
    ).scalars()
    affected = set(thread_ids)
    for thread_id in affected:
        await _refresh_thread_count(session, thread_id)
    await session.execute(
        delete(EmailThread).where(EmailThread.id.in_(affected), EmailThread.message_count == 0)
    )
    return len(ids)


async def purge_account(session: AsyncSession, account_id: uuid.UUID) -> int:
    result = await session.execute(delete(Email).where(Email.connected_account_id == account_id))
    await session.execute(delete(EmailThread).where(EmailThread.connected_account_id == account_id))
    return int(getattr(result, "rowcount", 0) or 0)


async def count_for_account(session: AsyncSession, account_id: uuid.UUID) -> int:
    return int(
        (
            await session.execute(
                select(func.count()).where(Email.connected_account_id == account_id)
            )
        ).scalar_one()
    )


GMAIL_CATEGORIES = {
    "primary": "CATEGORY_PERSONAL",
    "promotions": "CATEGORY_PROMOTIONS",
    "social": "CATEGORY_SOCIAL",
    "updates": "CATEGORY_UPDATES",
    "forums": "CATEGORY_FORUMS",
}


def filter_conditions(
    user_id: uuid.UUID,
    *,
    unread_only: bool = False,
    category: str | None = None,
    priority_levels: list[str] | None = None,
    action_required: bool = False,
    urgent: bool = False,
    gmail_category: str | None = None,
    important: bool = False,
) -> list[Any]:
    """WHERE clauses shared by the inbox list and bulk "select all matching" so both always
    mean the same set of emails."""
    from app.models import EmailInsight

    conds: list[Any] = [
        Email.user_id == user_id,
        ~Email.gmail_label_ids.overlap(["DRAFT", "SPAM", "TRASH"]),
    ]
    if unread_only:
        conds.append(Email.is_unread.is_(True))
    if category:
        conds.append(Email.labels.contains([category]))
    if priority_levels:
        conds.append(Email.priority_level.in_(priority_levels))
    if action_required:
        conds.append(
            or_(
                Email.action_required.is_(True),
                Email.id.in_(
                    select(EmailInsight.email_id).where(EmailInsight.action_required.is_(True))
                ),
            )
        )
    if urgent:
        conds.append(Email.urgent.is_(True))
    if gmail_category and gmail_category in GMAIL_CATEGORIES:
        conds.append(Email.gmail_label_ids.contains([GMAIL_CATEGORIES[gmail_category]]))
    if important:
        conds.append(
            or_(
                Email.priority_level.in_(["critical", "high"]),
                Email.gmail_label_ids.overlap(["IMPORTANT", "STARRED"]),
            )
        )
    return conds


async def ids_matching(
    session: AsyncSession, user_id: uuid.UUID, *, limit: int = 1000, **filters: Any
) -> list[uuid.UUID]:
    rows = await session.execute(
        select(Email.id)
        .where(*filter_conditions(user_id, **filters))
        .order_by(Email.internal_date.desc())
        .limit(limit)
    )
    return list(rows.scalars())


async def list_for_user(
    session: AsyncSession,
    user_id: uuid.UUID,
    *,
    limit: int,
    before: tuple[datetime, uuid.UUID] | None = None,
    unread_only: bool = False,
    category: str | None = None,
    priority_levels: list[str] | None = None,
    action_required: bool = False,
    urgent: bool = False,
    gmail_category: str | None = None,
    important: bool = False,
) -> list[Email]:
    stmt = select(Email).where(
        *filter_conditions(
            user_id,
            unread_only=unread_only,
            category=category,
            priority_levels=priority_levels,
            action_required=action_required,
            urgent=urgent,
            gmail_category=gmail_category,
            important=important,
        )
    )
    if before is not None:
        stmt = stmt.where(
            or_(
                Email.internal_date < before[0],
                and_(Email.internal_date == before[0], Email.id < before[1]),
            )
        )
    stmt = stmt.order_by(Email.internal_date.desc(), Email.id.desc()).limit(limit)
    return list((await session.execute(stmt)).scalars())


async def get_for_user(
    session: AsyncSession, user_id: uuid.UUID, email_id: uuid.UUID
) -> Email | None:
    return (
        await session.execute(select(Email).where(Email.id == email_id, Email.user_id == user_id))
    ).scalar_one_or_none()


async def get_thread_for_user(
    session: AsyncSession, user_id: uuid.UUID, thread_id: uuid.UUID
) -> tuple[EmailThread, list[Email]] | None:
    thread = (
        await session.execute(
            select(EmailThread).where(EmailThread.id == thread_id, EmailThread.user_id == user_id)
        )
    ).scalar_one_or_none()
    if thread is None:
        return None
    emails = (
        await session.execute(
            select(Email)
            .where(Email.thread_id == thread.id, Email.user_id == user_id)
            .order_by(Email.internal_date)
        )
    ).scalars()
    return thread, list(emails)
