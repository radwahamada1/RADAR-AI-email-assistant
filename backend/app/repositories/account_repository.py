"""SQL for connected accounts and their encrypted credentials. Every read is scoped by user."""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import delete, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import AccountStatus, ConnectedAccount, OAuthCredential
from app.security.vault import SealedSecret


async def upsert_google_account(
    session: AsyncSession,
    *,
    user_id: uuid.UUID,
    google_sub: str,
    email: str,
    scopes: list[str],
) -> tuple[ConnectedAccount, bool]:
    """Create or reactivate the account. Returns (account, needs_initial_sync)."""
    existing = (
        await session.execute(
            select(ConnectedAccount)
            .where(
                ConnectedAccount.provider == "google",
                ConnectedAccount.provider_account_sub == google_sub,
            )
            .with_for_update()
        )
    ).scalar_one_or_none()
    if existing is None:
        stmt = (
            insert(ConnectedAccount)
            .values(
                user_id=user_id,
                provider="google",
                provider_account_sub=google_sub,
                email=email,
                granted_scopes=scopes,
            )
            .returning(ConnectedAccount)
        )
        return (await session.execute(stmt)).scalar_one(), True

    was_disconnected = existing.status == AccountStatus.DISCONNECTED.value
    values: dict[str, Any] = {
        "email": email,
        "granted_scopes": scopes,
        "status": AccountStatus.ACTIVE.value,
        "last_sync_error": None,
    }
    if was_disconnected:  # data was purged on disconnect; start over
        values.update(sync_state="pending", gmail_history_id=None, initial_sync_completed_at=None)
    await session.execute(
        update(ConnectedAccount).where(ConnectedAccount.id == existing.id).values(**values)
    )
    await session.refresh(existing)
    needs_sync = was_disconnected or existing.initial_sync_completed_at is None
    return existing, needs_sync


async def store_credential(
    session: AsyncSession, *, account_id: uuid.UUID, sealed: SealedSecret
) -> None:
    stmt = (
        insert(OAuthCredential)
        .values(
            connected_account_id=account_id,
            refresh_token_ciphertext=sealed.ciphertext,
            wrapped_dek=sealed.wrapped_dek,
            key_version=sealed.key_version,
        )
        .on_conflict_do_update(
            index_elements=[OAuthCredential.connected_account_id],
            set_={
                "refresh_token_ciphertext": sealed.ciphertext,
                "wrapped_dek": sealed.wrapped_dek,
                "key_version": sealed.key_version,
            },
        )
    )
    await session.execute(stmt)


async def get_credential(session: AsyncSession, account_id: uuid.UUID) -> SealedSecret | None:
    row = (
        await session.execute(
            select(OAuthCredential).where(OAuthCredential.connected_account_id == account_id)
        )
    ).scalar_one_or_none()
    if row is None:
        return None
    return SealedSecret(row.refresh_token_ciphertext, row.wrapped_dek, row.key_version)


async def delete_credential(session: AsyncSession, account_id: uuid.UUID) -> None:
    await session.execute(
        delete(OAuthCredential).where(OAuthCredential.connected_account_id == account_id)
    )


async def list_for_user(session: AsyncSession, user_id: uuid.UUID) -> list[ConnectedAccount]:
    rows = await session.execute(
        select(ConnectedAccount)
        .where(
            ConnectedAccount.user_id == user_id,
            ConnectedAccount.status != AccountStatus.DISCONNECTED.value,
        )
        .order_by(ConnectedAccount.created_at)
    )
    return list(rows.scalars())


async def get_for_user(
    session: AsyncSession, user_id: uuid.UUID, account_id: uuid.UUID
) -> ConnectedAccount | None:
    return (
        await session.execute(
            select(ConnectedAccount).where(
                ConnectedAccount.id == account_id, ConnectedAccount.user_id == user_id
            )
        )
    ).scalar_one_or_none()


async def get_by_id(session: AsyncSession, account_id: uuid.UUID) -> ConnectedAccount | None:
    """System use only (workers acting on a job payload). Never call from request handlers."""
    return await session.get(ConnectedAccount, account_id)


async def lock_by_id(session: AsyncSession, account_id: uuid.UUID) -> ConnectedAccount | None:
    return (
        await session.execute(
            select(ConnectedAccount).where(ConnectedAccount.id == account_id).with_for_update()
        )
    ).scalar_one_or_none()


async def update_account(session: AsyncSession, account_id: uuid.UUID, **values: Any) -> None:
    await session.execute(
        update(ConnectedAccount).where(ConnectedAccount.id == account_id).values(**values)
    )


async def active_account_ids(session: AsyncSession) -> list[uuid.UUID]:
    """System use: accounts eligible for periodic incremental sync."""
    rows = await session.execute(
        select(ConnectedAccount.id).where(
            ConnectedAccount.status == AccountStatus.ACTIVE.value,
            ConnectedAccount.initial_sync_completed_at.is_not(None),
        )
    )
    return list(rows.scalars())
