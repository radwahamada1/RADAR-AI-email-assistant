"""SQL for users, sessions and OAuth state."""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import AuthSession, OAuthState, User
from app.security.vault import SealedSecret


async def upsert_user(
    session: AsyncSession, *, google_sub: str, email: str, display_name: str | None
) -> User:
    stmt = (
        insert(User)
        .values(google_sub=google_sub, primary_email=email, display_name=display_name)
        .on_conflict_do_update(
            index_elements=[User.google_sub],
            set_={"primary_email": email, "display_name": display_name, "deleted_at": None},
        )
        .returning(User)
    )
    return (await session.execute(stmt)).scalar_one()


async def get_user(session: AsyncSession, user_id: uuid.UUID) -> User | None:
    return await session.get(User, user_id)


# --- OAuth state -------------------------------------------------------------------------


async def create_oauth_state(
    session: AsyncSession,
    *,
    state_hash: bytes,
    sealed_verifier: SealedSecret,
    redirect_uri: str,
    scope_profile: str,
    now: datetime,
    expires_at: datetime,
) -> None:
    session.add(
        OAuthState(
            state_hash=state_hash,
            code_verifier_ciphertext=sealed_verifier.ciphertext,
            wrapped_dek=sealed_verifier.wrapped_dek,
            key_version=sealed_verifier.key_version,
            redirect_uri=redirect_uri,
            scope_profile=scope_profile,
            created_at=now,
            expires_at=expires_at,
        )
    )
    await session.flush()


async def consume_oauth_state(
    session: AsyncSession, *, state_hash: bytes, now: datetime
) -> OAuthState | None:
    """Atomically mark a state as used. Returns None if unknown, expired or already used."""
    stmt = (
        update(OAuthState)
        .where(
            OAuthState.state_hash == state_hash,
            OAuthState.consumed_at.is_(None),
            OAuthState.expires_at > now,
        )
        .values(consumed_at=now)
        .returning(OAuthState)
    )
    return (await session.execute(stmt)).scalar_one_or_none()


# --- Sessions ----------------------------------------------------------------------------


async def create_session(
    session: AsyncSession,
    *,
    user_id: uuid.UUID,
    family_id: uuid.UUID,
    access_token_hash: bytes,
    access_expires_at: datetime,
    refresh_token_hash: bytes,
    expires_at: datetime,
) -> AuthSession:
    row = AuthSession(
        user_id=user_id,
        family_id=family_id,
        access_token_hash=access_token_hash,
        access_expires_at=access_expires_at,
        refresh_token_hash=refresh_token_hash,
        expires_at=expires_at,
    )
    session.add(row)
    await session.flush()
    return row


async def find_active_by_access_hash(
    session: AsyncSession, access_hash: bytes, now: datetime
) -> AuthSession | None:
    stmt = select(AuthSession).where(
        AuthSession.access_token_hash == access_hash,
        AuthSession.revoked_at.is_(None),
        AuthSession.rotated_at.is_(None),
        AuthSession.access_expires_at > now,
        AuthSession.expires_at > now,
    )
    return (await session.execute(stmt)).scalar_one_or_none()


async def lock_by_refresh_hash(session: AsyncSession, refresh_hash: bytes) -> AuthSession | None:
    stmt = (
        select(AuthSession).where(AuthSession.refresh_token_hash == refresh_hash).with_for_update()
    )
    return (await session.execute(stmt)).scalar_one_or_none()


async def mark_rotated(session: AsyncSession, session_id: uuid.UUID, now: datetime) -> None:
    await session.execute(
        update(AuthSession).where(AuthSession.id == session_id).values(rotated_at=now)
    )


async def revoke_family(session: AsyncSession, family_id: uuid.UUID, now: datetime) -> int:
    result = await session.execute(
        update(AuthSession)
        .where(AuthSession.family_id == family_id, AuthSession.revoked_at.is_(None))
        .values(revoked_at=now)
    )
    return int(getattr(result, "rowcount", 0) or 0)


async def revoke_all_for_user(session: AsyncSession, user_id: uuid.UUID, now: datetime) -> int:
    result = await session.execute(
        update(AuthSession)
        .where(AuthSession.user_id == user_id, AuthSession.revoked_at.is_(None))
        .values(revoked_at=now)
    )
    return int(getattr(result, "rowcount", 0) or 0)
